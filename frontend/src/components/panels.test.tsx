import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { api } from "../services/projects";
import { answer, graph } from "../test/fixtures";
import ChatPanel from "./ChatPanel";
import EdgeDetails from "./EdgeDetails";
import FileDetails from "./FileDetails";
import PipelineBar from "./PipelineBar";
import UploadPanel, { selectFolderFiles } from "./UploadPanel";

const chat = {
  turns: [], busy: false, ready: true, model: null, evidenceOnly: false,
  onEvidenceOnly: () => {}, onAsk: () => {}, onShow: () => {},
  onOpenSource: () => {}, onOpenEdge: () => {},
};

describe("ChatPanel", () => {
  it("sends a trimmed question", () => {
    const onAsk = vi.fn();
    render(<ChatPanel {...chat} onAsk={onAsk} />);

    fireEvent.change(screen.getByLabelText("Question"), { target: { value: "  hi  " } });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));

    expect(onAsk).toHaveBeenCalledWith("hi");
  });

  it("waits for the search index", () => {
    render(<ChatPanel {...chat} ready={false} />);

    expect(screen.getByRole("button", { name: "Ask" })).toBeDisabled();
    expect(screen.getByText(/need the search index/)).toBeInTheDocument();
  });

  it("shows answers as plain text with status, warnings and evidence", () => {
    const onOpenEdge = vi.fn();
    const { container } = render(
      <ChatPanel {...chat} onOpenEdge={onOpenEdge} turns={[{ id: 1, label: "q", answer }]} />);

    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText(/<img src=x/)).toBeInTheDocument();
    expect(screen.getByText("INFERRED")).toBeInTheDocument();
    expect(screen.getByText("Step R1 is inferred.")).toBeInTheDocument();
    expect(screen.getByText(/not proof it is correct/)).toBeInTheDocument();
    fireEvent.click(screen.getByText("[R1]"));
    expect(onOpenEdge).toHaveBeenCalledWith("request");
  });
});

describe("UploadPanel", () => {
  const file = (path: string, size = 3) => {
    const made = new File(["x".repeat(size)], path.split("/").pop()!);
    Object.defineProperty(made, "webkitRelativePath", { value: path });
    return made;
  };

  it("leaves out ignored folders, secrets and large files", () => {
    const chosen = selectFolderFiles([
      file("shop/app.py"), file("shop/node_modules/x/i.js"), file("shop/.env"),
      file("shop/server.pem"), file("shop/big.js", 1024 * 1024 + 1),
    ]);

    expect(chosen.wanted.map((item) => item.path)).toEqual(["shop/app.py"]);
    expect(chosen).toMatchObject({ name: "shop", leftOut: 4 });
  });

  it("shows why an upload was rejected", async () => {
    vi.spyOn(api, "uploadZip").mockRejectedValue(new Error("Archive is too large."));
    render(<UploadPanel onUploaded={() => {}} />);

    fireEvent.change(screen.getByLabelText("ZIP archive"), {
      target: { files: [new File(["x"], "a.zip")] },
    });

    expect(await screen.findByRole("alert")).toHaveTextContent("Archive is too large.");
  });
});

describe("PipelineBar", () => {
  it("runs the steps in order and keeps the graph if indexing fails", async () => {
    const order: string[] = [];
    vi.spyOn(api, "analyze").mockImplementation(async () => order.push("analyse"));
    vi.spyOn(api, "buildGraph").mockImplementation(async () => order.push("graph"));
    vi.spyOn(api, "buildIndex").mockRejectedValue(new Error("Model not downloaded."));
    const onGraph = vi.fn(async () => { order.push("show"); });
    const onIndexed = vi.fn();
    render(<PipelineBar projectId="p" hasGraph={false} indexed={false} onGraph={onGraph} onIndexed={onIndexed} />);

    fireEvent.click(screen.getByRole("button", { name: "Prepare project" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Creating the search index failed. Model not downloaded.");
    expect(order).toEqual(["analyse", "graph", "show"]);
    expect(onIndexed).not.toHaveBeenCalled();
  });
});

describe("details", () => {
  const content = { path: "a.py", language: "Python", content: "one\ntwo\nthree" };

  it("lists a file's contents and its relationships", async () => {
    vi.spyOn(api, "file").mockResolvedValue(content);
    vi.spyOn(api, "fileAnalysis").mockResolvedValue({
      status: "ok", errors: [],
      imports: [{ module: "os", line: 1, names: [] }],
      symbols: [{ kind: "function", qualified_name: "start", line: 2 }],
    });
    render(
      <FileDetails projectId="p" graph={graph} node={graph.nodes[0]} onNode={() => {}}
        onEdge={() => {}} onFocus={() => {}} onFlow={() => {}} onExplain={() => {}} onImpact={() => {}}
        connectFrom={null} onConnectFrom={() => {}} onConnectTo={() => {}} />);

    expect(await screen.findByText("start (line 2)")).toBeInTheDocument();
    expect(screen.getByText("os (line 1)")).toBeInTheDocument();
    // Only the library is outside this file; calls within it are not listed.
    expect(screen.getByText("Depends on (outgoing) (1)")).toBeInTheDocument();
    expect(screen.getByText("three")).toBeInTheDocument();
  });

  it("shows the evidence and source line for a relationship", async () => {
    vi.spyOn(api, "file").mockResolvedValue(content);
    render(<EdgeDetails projectId="p" graph={graph} edges={[graph.edges[1]]} onNode={() => {}} />);

    expect(screen.getByText("because request")).toBeInTheDocument();
    expect(screen.getByText("INFERRED")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("two")).toBeInTheDocument());
  });
});
