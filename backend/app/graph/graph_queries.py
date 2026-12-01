"""Questions you can ask a knowledge graph."""

from collections import deque
from typing import Literal

import networkx as nx
from pydantic import BaseModel

from app.graph.graph_store import to_networkx
from app.graph.models import Edge, EdgeType, Graph, Node, NodeType, Status

# Relationships that describe behaviour, followed when tracing a flow.
FLOW_TYPES = frozenset({
    EdgeType.CALLS, EdgeType.HANDLES_EVENT, EdgeType.RENDERS, EdgeType.CALLS_API,
    EdgeType.CONNECTS_TO_DATABASE, EdgeType.LOADS_MODEL, EdgeType.USES_MODEL,
})
_WEAKNESS = [Status.VERIFIED, Status.INFERRED, Status.UNRESOLVED]
MAX_STEPS = 500


class NodeNotFoundError(Exception):
    pass


class NodeDetail(BaseModel):
    node: Node
    incoming: list[Edge]
    outgoing: list[Edge]
    neighbours: list[Node]


class Step(BaseModel):
    depth: int
    from_node: str
    to_node: str
    # True for "endpoint -> handler", which follows EXPOSES_API backwards.
    reversed: bool
    edge: Edge


class Trace(BaseModel):
    start: str
    steps: list[Step]
    nodes: list[Node]
    truncated: bool = False


class PathResult(BaseModel):
    found: bool
    status: Status | None = None  # the weakest relationship on the path
    steps: list[Step] = []
    nodes: list[Node] = []


class Cycle(BaseModel):
    files: list[str]  # every file in this tangle of mutual imports
    example: list[Edge]  # one concrete loop inside it
    status: Status


class GraphQueries:
    def __init__(self, graph: Graph) -> None:
        self.data = graph
        self.graph = to_networkx(graph)

    def node(self, node_id: str) -> Node:
        if node_id not in self.graph:
            raise NodeNotFoundError(node_id)
        return self.graph.nodes[node_id]["data"]

    def detail(self, node_id: str) -> NodeDetail:
        node = self.node(node_id)
        incoming = [d for *_, d in self.graph.in_edges(node_id, data="data")]
        outgoing = [d for *_, d in self.graph.out_edges(node_id, data="data")]
        others = {e.source for e in incoming} | {e.target for e in outgoing}
        return NodeDetail(node=node, incoming=incoming, outgoing=outgoing,
                          neighbours=[self.node(n) for n in sorted(others - {node_id})])

    def search(self, text: str, kind: NodeType | None = None, limit: int = 50) -> list[Node]:
        needle = text.casefold()
        found = [
            n for n in self.data.nodes
            if (kind is None or n.type == kind)
            and (needle in n.label.casefold() or needle in (n.path or "").casefold())
        ]
        found.sort(key=lambda n: (n.label.casefold() != needle, len(n.label), n.id))
        return found[:limit]

    def view(
        self, level: Literal["full", "file"] = "full",
        types: set[EdgeType] | None = None, statuses: set[Status] | None = None,
    ) -> Graph:
        """A filtered copy. "file" level folds symbols into their files."""
        edges = [
            e for e in self.data.edges
            if (not types or e.type in types) and (not statuses or e.status in statuses)
        ]
        if level == "file":
            edges = self._fold(edges)
        used = {e.source for e in edges} | {e.target for e in edges}
        filtered = bool(types or statuses or level == "file")
        nodes = [n for n in self.data.nodes if not filtered or n.id in used
                 or (level == "file" and n.type == NodeType.FILE)]
        return self.data.model_copy(update={"nodes": nodes, "edges": edges})

    def _fold(self, edges: list[Edge]) -> list[Edge]:
        def owner(node_id: str) -> str:
            node = self.node(node_id)
            if node.type in (NodeType.FUNCTION, NodeType.CLASS, NodeType.API_ENDPOINT):
                return f"file:{node.path}"
            return node_id

        folded: dict[tuple[str, str, EdgeType, Status], Edge] = {}
        for edge in edges:
            if edge.type in (EdgeType.CONTAINS, EdgeType.DEFINES, EdgeType.EXPOSES_API):
                continue
            source, target = owner(edge.source), owner(edge.target)
            if source == target:
                continue
            key = (source, target, edge.type, edge.status)
            if key in folded:
                folded[key].occurrences += edge.occurrences
            else:
                folded[key] = edge.model_copy(update={"source": source, "target": target})
        return list(folded.values())

    # ---- traversal ---------------------------------------------------------

    def moves(self, node_id: str, include_unresolved: bool) -> list[Step]:
        """Where behaviour can go next from a node."""
        moves = [
            Step(depth=0, from_node=node_id, to_node=target, reversed=False, edge=edge)
            for _, target, edge in self.graph.out_edges(node_id, data="data")
            if edge.type in FLOW_TYPES
        ]
        if self.node(node_id).type == NodeType.API_ENDPOINT:
            moves += [
                Step(depth=0, from_node=node_id, to_node=source, reversed=True, edge=edge)
                for source, _, edge in self.graph.in_edges(node_id, data="data")
                if edge.type == EdgeType.EXPOSES_API
            ]
        if not include_unresolved:
            moves = [m for m in moves if m.edge.status != Status.UNRESOLVED]
        return sorted(moves, key=lambda m: (_WEAKNESS.index(m.edge.status),
                                            m.edge.line or 0, m.to_node))

    def flow(self, start: str, depth: int = 10, include_unresolved: bool = True) -> Trace:
        """Breadth-first walk: everything reachable, nearest steps first.

        This lists possible paths found in the code, not an execution order.
        """
        first = self.node(start)
        queue: deque[tuple[str, int]] = deque([(start, 0)])
        if first.type == NodeType.FILE:  # a file starts from everything it defines
            queue.extend(
                (n.id, 0) for n in self.data.nodes
                if n.path == first.path and n.type in (NodeType.FUNCTION, NodeType.CLASS))
        visited = {node_id for node_id, _ in queue}
        steps: list[Step] = []
        truncated = False
        while queue and not truncated:
            node_id, level = queue.popleft()
            if level >= depth:
                continue
            for move in self.moves(node_id, include_unresolved):
                if len(steps) >= MAX_STEPS:
                    truncated = True
                    break
                steps.append(move.model_copy(update={"depth": level + 1}))
                if move.to_node not in visited:
                    visited.add(move.to_node)
                    queue.append((move.to_node, level + 1))
        involved = {start} | {s.from_node for s in steps} | {s.to_node for s in steps}
        return Trace(start=start, steps=steps, truncated=truncated,
                     nodes=[self.node(n) for n in sorted(involved)])

    def path(self, source: str, target: str, include_unresolved: bool = False) -> PathResult:
        """The strongest path first: verified only, then with inferred links."""
        return self.path_between([source], [target], include_unresolved)

    def path_between(
        self, sources: list[str], targets: list[str], include_unresolved: bool = False
    ) -> PathResult:
        """The strongest path from any of ``sources`` to any of ``targets``."""
        for node_id in (*sources, *targets):
            self.node(node_id)
        wanted = set(targets)
        limit = 2 if include_unresolved else 1
        for weakest in range(limit + 1):
            previous: dict[str, Step | None] = dict.fromkeys(sources)
            queue = deque(sources)
            reached = next((s for s in sources if s in wanted), None)
            while queue and reached is None:
                for move in self.moves(queue.popleft(), include_unresolved):
                    if (_WEAKNESS.index(move.edge.status) <= weakest
                            and move.to_node not in previous):
                        previous[move.to_node] = move
                        queue.append(move.to_node)
                        if reached is None and move.to_node in wanted:
                            reached = move.to_node
            if reached is not None:
                steps: list[Step] = []
                current = reached
                while (step := previous[current]) is not None:
                    steps.append(step)
                    current = step.from_node
                steps = [s.model_copy(update={"depth": i + 1})
                         for i, s in enumerate(reversed(steps))]
                used = [current] + [s.to_node for s in steps]
                status = max((s.edge.status for s in steps), key=_WEAKNESS.index,
                             default=Status.VERIFIED)
                return PathResult(found=True, status=status, steps=steps,
                                  nodes=[self.node(n) for n in used])
        return PathResult(found=False)

    def cycles(self) -> list[Cycle]:
        """Circular file imports, one report per strongly connected group."""
        imports = nx.DiGraph()
        for edge in self.data.edges:
            if (edge.type == EdgeType.IMPORTS and edge.status != Status.UNRESOLVED
                    and edge.source.startswith("file:") and edge.target.startswith("file:")
                    and edge.source != edge.target):
                current = imports.get_edge_data(edge.source, edge.target)
                if current is None or edge.status == Status.VERIFIED:
                    imports.add_edge(edge.source, edge.target, data=edge)
        results = []
        for group in nx.strongly_connected_components(imports):
            if len(group) < 2:
                continue
            loop = nx.find_cycle(imports.subgraph(group), source=min(group))
            example = [imports.edges[a, b]["data"] for a, b, *_ in loop]
            results.append(Cycle(
                files=sorted(n.removeprefix("file:") for n in group), example=example,
                status=max((e.status for e in example), key=_WEAKNESS.index)))
        return sorted(results, key=lambda c: c.files)
