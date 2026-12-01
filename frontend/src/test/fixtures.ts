import type { Answer, Graph, GraphEdge, GraphNode, Status } from "../types/api";

export const node = (id: string, type = "function", path: string | null = "a.py"): GraphNode => ({
  id, type, label: id.split("::").pop()!, path, line: 1, end_line: 2, language: "Python",
});

export const edge = (
  id: string, source: string, target: string, type = "CALLS", status: Status = "VERIFIED",
): GraphEdge => ({
  id, source, target, type, status, source_file: "a.py", line: 2, confidence: "high",
  evidence: `because ${id}`, occurrences: 1, lines: [],
});

export const graph: Graph = {
  nodes: [
    node("file:a.py", "file"), node("start"), node("api", "api_endpoint"), node("handler"),
    node("lib", "external", null),
  ],
  edges: [
    edge("defines", "file:a.py", "start", "DEFINES"),
    edge("request", "start", "api", "CALLS_API", "INFERRED"),
    edge("exposes", "handler", "api", "EXPOSES_API"),
    edge("uses", "start", "lib"),
  ],
  warnings: [],
};

export const answer: Answer = {
  question: "What happens?", answer: "<img src=x onerror=alert(1)> It starts [S1].",
  model: "m", grounding: "cited", warnings: ["Step R1 is inferred."],
  highlight: { node_ids: ["start", "api"], edge_ids: ["request"] },
  flow: [{
    id: "R1", from_label: "start", to_label: "POST /x", type: "CALLS_API", status: "INFERRED",
    source_file: "a.py", line: 2, edge_id: "request",
  }],
  sources: [{ id: "S1", path: "a.py", start_line: 1, end_line: 2, symbol: "start", text: "def start():" }],
};
