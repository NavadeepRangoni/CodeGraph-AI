/** Decide what the graph canvas shows, and where. No React here. */
import { Graph as Layout, layout } from "@dagrejs/dagre";
import type { Graph, GraphEdge, GraphNode, Status } from "../types/api";

export const MAX_NODES = 150;
export const NODE_WIDTH = 230;
export const NODE_HEIGHT = 54;
const STRUCTURE = new Set(["CONTAINS", "DEFINES"]);
const WEAKNESS: Status[] = ["VERIFIED", "INFERRED", "UNRESOLVED"];

export type View =
  | { kind: "files" }
  | { kind: "code" }
  | { kind: "focus"; nodeId: string }
  | { kind: "path"; title: string; nodeIds: string[]; edgeIds: string[] };

export interface Filters {
  hiddenTypes: ReadonlySet<string>;
  statuses: ReadonlySet<Status>;
  libraries: boolean;
}

/** One drawn line. It may stand for several relationships between two nodes. */
export interface Link {
  id: string;
  source: string;
  target: string;
  label: string;
  status: Status; // the weakest of the relationships it stands for
  edges: GraphEdge[];
}

export interface Visible {
  nodes: GraphNode[];
  links: Link[];
  hidden: number; // nodes left out to keep the picture readable
  vertical: boolean; // a path is a long chain, which reads best top to bottom
}

export function visibleGraph(
  full: Graph, files: Graph, view: View, filters: Filters,
): Visible {
  const graph = view.kind === "files" ? files : full;
  const byId = new Map(graph.nodes.map((node) => [node.id, node]));
  const wantedEdges = view.kind === "path" ? new Set(view.edgeIds) : null;

  const edges = graph.edges.filter((edge) => {
    if (wantedEdges) return wantedEdges.has(edge.id);
    if (filters.hiddenTypes.has(edge.type) || !filters.statuses.has(edge.status)) {
      return false;
    }
    if (view.kind !== "focus" && STRUCTURE.has(edge.type)) return false;
    if (!filters.libraries && view.kind !== "focus") {
      const ends = [byId.get(edge.source), byId.get(edge.target)];
      if (ends.some((node) => node?.type === "external")) return false;
    }
    return true;
  });

  let ids = new Set<string>();
  if (view.kind === "path") {
    // Nodes that no step touches are only shown when there are no steps at all.
    if (edges.length === 0) ids = new Set(view.nodeIds.filter((id) => byId.has(id)));
  } else if (view.kind === "focus") {
    if (byId.has(view.nodeId)) ids.add(view.nodeId);
  }
  for (const edge of edges) {
    if (view.kind === "focus"
      && edge.source !== view.nodeId && edge.target !== view.nodeId) continue;
    ids.add(edge.source);
    ids.add(edge.target);
  }
  if (view.kind === "files") {
    for (const node of graph.nodes) if (node.type === "file") ids.add(node.id);
  }

  // When there is too much to draw, keep the best connected nodes.
  const degree = new Map<string, number>();
  for (const edge of edges) {
    for (const end of [edge.source, edge.target]) {
      degree.set(end, (degree.get(end) ?? 0) + 1);
    }
  }
  const first = view.kind === "focus" ? view.nodeId : null;
  const ranked = [...ids].filter((id) => byId.has(id)).sort(
    (a, b) => Number(b === first) - Number(a === first)
      || (degree.get(b) ?? 0) - (degree.get(a) ?? 0) || a.localeCompare(b),
  );
  const kept = new Set(ranked.slice(0, MAX_NODES));

  const links = new Map<string, Link>();
  for (const edge of edges) {
    if (!kept.has(edge.source) || !kept.has(edge.target)) continue;
    // In a path, a request is drawn travelling from the endpoint to its handler.
    const reverse = view.kind === "path" && edge.type === "EXPOSES_API";
    const source = reverse ? edge.target : edge.source;
    const target = reverse ? edge.source : edge.target;
    const key = JSON.stringify([source, target]);
    const link = links.get(key)
      ?? { id: key, source, target, label: "", status: "VERIFIED" as Status, edges: [] };
    link.edges.push(edge);
    links.set(key, link);
  }
  for (const link of links.values()) {
    const names = [...new Set(link.edges.map((edge) =>
      view.kind === "path" && edge.type === "EXPOSES_API" ? "HANDLED BY" : edge.type))];
    link.status = link.edges.reduce<Status>((worst, edge) =>
      WEAKNESS.indexOf(edge.status) > WEAKNESS.indexOf(worst) ? edge.status : worst,
    "VERIFIED");
    link.label = names[0] + (names.length > 1 ? ` +${names.length - 1}` : "")
      + (link.status === "VERIFIED" ? "" : ` (${link.status.toLowerCase()})`);
  }
  return {
    nodes: ranked.slice(0, MAX_NODES).map((id) => byId.get(id)!),
    links: [...links.values()],
    hidden: Math.max(0, ranked.length - MAX_NODES),
    vertical: view.kind === "path",
  };
}

/** Layered positions, so dependencies read like a flow. */
export function positions(visible: Visible): Map<string, { x: number; y: number }> {
  const graph = new Layout();
  graph.setGraph(visible.vertical
    ? { rankdir: "TB", nodesep: 40, ranksep: 56 }
    : { rankdir: "LR", nodesep: 24, ranksep: 110 });
  graph.setDefaultEdgeLabel(() => ({}));
  for (const node of visible.nodes) {
    graph.setNode(node.id, { width: NODE_WIDTH, height: NODE_HEIGHT });
  }
  for (const link of visible.links) graph.setEdge(link.source, link.target);
  layout(graph);
  return new Map(visible.nodes.map((node) => {
    const { x = 0, y = 0 } = graph.node(node.id);
    return [node.id, { x: x - NODE_WIDTH / 2, y: y - NODE_HEIGHT / 2 }];
  }));
}

export function searchNodes(graph: Graph, text: string, limit = 20): GraphNode[] {
  const needle = text.trim().toLowerCase();
  if (!needle) return [];
  return graph.nodes
    .filter((node) => node.label.toLowerCase().includes(needle)
      || (node.path ?? "").toLowerCase().includes(needle))
    .sort((a, b) => Number(b.label.toLowerCase() === needle)
      - Number(a.label.toLowerCase() === needle) || a.label.length - b.label.length)
    .slice(0, limit);
}

/** A node and, for a file, everything defined in it. */
export function members(graph: Graph, node: GraphNode): Set<string> {
  if (node.type !== "file") return new Set([node.id]);
  return new Set(graph.nodes
    .filter((other) => other.path === node.path && other.type !== "folder")
    .map((other) => other.id));
}
