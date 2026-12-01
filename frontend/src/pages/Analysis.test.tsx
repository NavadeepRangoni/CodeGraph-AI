import { fireEvent, render, screen } from "@testing-library/react";
import { AxiosError, AxiosHeaders } from "axios";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../services/projects";
import { answer, graph } from "../test/fixtures";
import type { Visible } from "../utils/graphView";
import Analysis from "./Analysis";

// The real canvas needs browser layout; here we only care what it is given.
vi.mock("../components/GraphCanvas", () => ({
  default: ({ visible }: { visible: Visible }) => (
    <div data-testid="canvas">{visible.nodes.map((n) => n.id).sort().join(",")}</div>
  ),
}));

const missing = () => {
  const config = { headers: new AxiosHeaders() };
  return new AxiosError("no", "404", config, {}, {
    status: 404, statusText: "", headers: {}, config, data: { detail: "No graph found." },
  });
};

describe("Analysis page", () => {
  beforeEach(() => {
    vi.spyOn(api, "getProject").mockResolvedValue({
      id: "p", name: "shop", source: "zip", created_at: "", file_count: 1, total_bytes: 1,
      languages: {}, frameworks: [], warnings: [], skipped: { total: 0, by_reason: {} },
    });
    vi.spyOn(api, "tree").mockResolvedValue({
      name: "shop", path: "", type: "folder", language: null,
      children: [{ name: "a.py", path: "a.py", type: "file", language: "Python", children: [] }],
    });
    vi.spyOn(api, "llmStatus").mockResolvedValue({
      reachable: false, installed: false, model: "m", message: "Ollama is not running.",
    });
    vi.spyOn(api, "indexStatus").mockResolvedValue({ indexed: true, current: true });
  });

  it("offers to prepare a project that has no graph", async () => {
    vi.spyOn(api, "graph").mockRejectedValue(missing());
    render(<Analysis projectId="p" onBack={() => {}} />);

    expect(await screen.findByText(/No graph yet/)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("asks a question and shows the answer's path in the graph", async () => {
    vi.spyOn(api, "graph").mockResolvedValue(graph);
    const ask = vi.spyOn(api, "ask").mockResolvedValue(answer);
    render(<Analysis projectId="p" onBack={() => {}} />);
    await screen.findByTestId("canvas");
    expect(await screen.findByText(/Ollama is not running/)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Question"), { target: { value: "What happens?" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));

    expect(await screen.findByText("Step R1 is inferred.")).toBeInTheDocument();
    expect(screen.getByTestId("canvas")).toHaveTextContent("api,start");
    expect(ask).toHaveBeenCalledWith("p", "What happens?", false);
  });

  it("shows what a change may affect, in a list and in the graph", async () => {
    vi.spyOn(api, "graph").mockResolvedValue(graph);
    vi.spyOn(api, "file").mockResolvedValue({ path: "a.py", language: "Python", content: "x" });
    vi.spyOn(api, "fileAnalysis").mockRejectedValue(missing());
    const impact = vi.spyOn(api, "impact").mockResolvedValue({
      node: graph.nodes[0], members: ["start"], endpoints: [], truncated: false,
      importing_files: [], notes: ["May be affected."],
      files: [{ path: "b.py", status: "INFERRED", count: 1 }],
      affected: [{
        node: graph.nodes[3], depth: 2, status: "INFERRED", depends_on: "start",
        edge: graph.edges[1],
      }],
    });
    render(<Analysis projectId="p" onBack={() => {}} />);
    await screen.findByTestId("canvas");
    fireEvent.click(await screen.findByRole("button", { name: "a.py" }));

    fireEvent.click(await screen.findByRole("button", { name: "Impact of changing this" }));

    expect(await screen.findByText("Impact of changing file:a.py")).toBeInTheDocument();
    expect(screen.getByText("May be affected.")).toBeInTheDocument();
    expect(screen.getByText("2 steps away · CALLS_API")).toBeInTheDocument();
    expect(impact).toHaveBeenCalledWith("p", "file:a.py");
    expect(screen.getByTestId("canvas")).toHaveTextContent("api,start");
  });

  it("opens file details from the explorer", async () => {
    vi.spyOn(api, "graph").mockResolvedValue(graph);
    vi.spyOn(api, "file").mockResolvedValue({ path: "a.py", language: "Python", content: "x" });
    vi.spyOn(api, "fileAnalysis").mockRejectedValue(missing());
    render(<Analysis projectId="p" onBack={() => {}} />);
    await screen.findByTestId("canvas");

    fireEvent.click(await screen.findByRole("button", { name: "a.py" }));

    expect(await screen.findByText("Source preview")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
