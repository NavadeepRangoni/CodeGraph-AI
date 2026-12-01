import { describe, expect, it } from "vitest";
import { edge, graph, node } from "../test/fixtures";
import type { Graph } from "../types/api";
import { MAX_NODES, positions, searchNodes, visibleGraph, type Filters } from "./graphView";

const filters: Filters = {
  hiddenTypes: new Set(), statuses: new Set(["VERIFIED", "INFERRED", "UNRESOLVED"]),
  libraries: false,
};
const ids = (items: { id: string }[]) => items.map((item) => item.id).sort();

describe("visibleGraph", () => {
  it("hides structure and libraries in the function view", () => {
    const shown = visibleGraph(graph, graph, { kind: "code" }, filters);

    expect(ids(shown.nodes)).toEqual(["api", "handler", "start"]);
    expect(shown.links.flatMap((l) => l.edges.map((e) => e.id)).sort()).toEqual(["exposes", "request"]);
  });

  it("applies the status filter and the library switch", () => {
    const shown = visibleGraph(graph, graph, { kind: "code" },
      { ...filters, statuses: new Set(["VERIFIED"] as const), libraries: true });

    expect(ids(shown.nodes)).toContain("lib");
    expect(shown.links.every((l) => l.status === "VERIFIED")).toBe(true);
  });

  it("never draws a mixed line as verified", () => {
    const mixed: Graph = {
      nodes: [node("a"), node("b")], warnings: [],
      edges: [edge("1", "a", "b"), edge("2", "a", "b", "RENDERS", "INFERRED")],
    };

    const [link] = visibleGraph(mixed, mixed, { kind: "code" }, filters).links;

    expect(link.status).toBe("INFERRED");
    expect(link.label).toBe("CALLS +1 (inferred)");
  });

  it("turns an endpoint step towards its handler in a path", () => {
    const shown = visibleGraph(graph, graph, {
      kind: "path", title: "t", nodeIds: ["start", "api", "handler"], edgeIds: ["request", "exposes"],
    }, { ...filters, statuses: new Set() });

    const back = shown.links.find((l) => l.target === "handler")!;
    expect(back.source).toBe("api");
    expect(back.label).toBe("HANDLED BY");
    expect(shown.vertical).toBe(true);
  });

  it("shows only direct neighbours when focused", () => {
    const shown = visibleGraph(graph, graph, { kind: "focus", nodeId: "handler" }, filters);

    expect(ids(shown.nodes)).toEqual(["api", "handler"]);
  });

  it("limits the picture and says how much is hidden", () => {
    const many = Array.from({ length: MAX_NODES + 20 }, (_, i) => node(`f${i}`));
    const big: Graph = {
      nodes: many, warnings: [],
      edges: many.slice(1).map((n, i) => edge(`e${i}`, "f0", n.id)),
    };

    const shown = visibleGraph(big, big, { kind: "code" }, filters);

    expect(shown.nodes).toHaveLength(MAX_NODES);
    expect(shown.hidden).toBe(20);
    expect(shown.nodes[0].id).toBe("f0");
    const drawn = new Set(shown.nodes.map((n) => n.id));
    expect(shown.links.every((l) => drawn.has(l.source) && drawn.has(l.target))).toBe(true);
  });

  it("lays a chain out from left to right", () => {
    const shown = visibleGraph(graph, graph, { kind: "code" }, filters);
    const placed = positions(shown);

    expect(placed.get("start")!.x).toBeLessThan(placed.get("api")!.x);
  });

  it("finds nodes by name, best match first", () => {
    expect(searchNodes(graph, "API")[0].id).toBe("api");
    expect(searchNodes(graph, "  ")).toEqual([]);
  });
});
