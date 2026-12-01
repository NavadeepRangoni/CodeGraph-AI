import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { api } from "../services/projects";
import type { Candidate } from "../types/api";
import InsightsPanel from "./InsightsPanel";

const candidate = (name: string, verdict: Candidate["verdict"]): Candidate => ({
  node_id: `function:a.py::${name}`, kind: "function", name, path: "a.py", line: 3,
  verdict, confidence: "low", reasons: ["no call was found"],
});

const open = (name: string) =>
  fireEvent.click(screen.getByRole("button", { name: new RegExp(`${name}$`) }));

describe("InsightsPanel", () => {
  it("lists unused candidates with their caveats and opens them", async () => {
    const unused = vi.spyOn(api, "unused").mockResolvedValue({
      symbols: [candidate("lonely", "no_mention"), candidate("maybe", "mentioned")],
      files: [], truncated: false, notes: ["These are candidates, not proof."],
    });
    const onNode = vi.fn();
    render(<InsightsPanel projectId="p" onNode={onNode} />);
    expect(unused).not.toHaveBeenCalled();

    open("Unused code");
    fireEvent.click(screen.getByRole("button", { name: "Find unused code" }));

    expect(await screen.findByText("These are candidates, not proof.")).toBeInTheDocument();
    expect(screen.getByText("Name appears nowhere else (1)")).toBeInTheDocument();
    expect(screen.getByText("Weaker: name appears elsewhere (1)")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "lonely" }));
    expect(onNode).toHaveBeenCalledWith("function:a.py::lonely");

    open("Unused code"); // fold and unfold: the report is still there
    open("Unused code");
    expect(unused).toHaveBeenCalledTimes(1);
  });

  it("shows pipeline stages that have steps, with their status", async () => {
    vi.spyOn(api, "mlPipeline").mockResolvedValue({
      libraries: ["sklearn"], links: [], truncated: false, notes: [],
      stages: [
        { key: "loading", title: "Loading", steps: [] },
        {
          key: "training", title: "Training",
          steps: [{
            id: "1", call: "model.fit", path: "t.py", line: 4, caller: "train",
            node_id: "function:t.py::train", status: "INFERRED", basis: "method name",
          }],
        },
      ],
    });
    render(<InsightsPanel projectId="p" onNode={() => {}} />);

    open("ML pipeline");
    fireEvent.click(screen.getByRole("button", { name: "Show ML pipeline" }));

    expect(await screen.findByRole("button", { name: "model.fit" })).toBeInTheDocument();
    expect(screen.getByText("INFERRED")).toBeInTheDocument();
    expect(screen.queryByText("Loading")).toBeNull();
  });

  it("shows the architecture document as text, never as HTML", async () => {
    vi.spyOn(api, "architecture").mockResolvedValue("# Report <img src=x>");
    const { container } = render(<InsightsPanel projectId="p" onNode={() => {}} />);

    open("Architecture");
    fireEvent.click(screen.getByRole("button", { name: "Write architecture document" }));

    expect(await screen.findByText("# Report <img src=x>")).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByRole("button", { name: "Download .md" })).toBeInTheDocument();
  });

  it("compares with another project and reports a missing graph", async () => {
    const summary = (id: string) => ({
      id, name: id, source: "zip" as const, created_at: "2026-01-01T00:00:00Z",
      file_count: 1, total_bytes: 1, languages: {},
    });
    vi.spyOn(api, "listProjects").mockResolvedValue([summary("p"), summary("next")]);
    const compare = vi.spyOn(api, "compare").mockRejectedValue(new Error("No graph found."));
    render(<InsightsPanel projectId="p" onNode={() => {}} />);

    open("Compare");
    await screen.findByRole("option", { name: /next/ });
    expect(screen.queryByRole("option", { name: /^p / })).toBeNull();
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "next" } });
    fireEvent.click(screen.getByRole("button", { name: "Compare" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("No graph found.");
    expect(compare).toHaveBeenCalledWith("next", "p");
  });
});
