"""Find code through the knowledge graph.

1. Pick starting nodes whose names match the question.
2. Follow relationships outwards, preferring short and VERIFIED paths.
3. Return the code chunks that belong to the nodes reached.
Unresolved relationships are never followed.
"""

import heapq
import math
from collections import Counter, defaultdict
from dataclasses import dataclass

from app.graph.graph_queries import GraphQueries
from app.graph.models import Edge, EdgeType, Node, NodeType, Status
from app.rag.keyword import query_terms, tokenize
from app.rag.models import Chunk, Relationship

_SEEDABLE = (NodeType.FUNCTION, NodeType.CLASS, NodeType.API_ENDPOINT, NodeType.FILE)
_UI_WORDS = frozenset(
    "click clicks clicked button press presses submit submits form tap".split())
_CALLER_TYPES = (EdgeType.CALLS, EdgeType.HANDLES_EVENT, EdgeType.CALLS_API,
                 EdgeType.RENDERS)
_MAX_SEEDS = 5
_MAX_NODES = 200
_MAX_DEPTH = 8
_MAX_RELATIONSHIPS = 60
_HOP = 0.85
_INFERRED = 0.7
_BACKWARDS = 0.5
_ORDER = (Status.VERIFIED, Status.INFERRED, Status.UNRESOLVED)


@dataclass(frozen=True)
class GraphHit:
    chunk_id: str
    score: float
    reason: str
    # None: the name itself matched, so no relationship was needed.
    path_status: Status | None


@dataclass(frozen=True)
class _Visit:
    score: float
    node_id: str
    status: Status
    reason: str
    depth: int
    edge: Edge | None


def _weakest(first: Status, second: Status) -> Status:
    return max(first, second, key=_ORDER.index)


class GraphRetriever:
    def __init__(self, queries: GraphQueries, chunks: list[Chunk]) -> None:
        self.queries = queries
        self.by_node: dict[str, list[Chunk]] = defaultdict(list)
        self.by_path: dict[str, list[Chunk]] = defaultdict(list)
        for chunk in chunks:
            self.by_node[chunk.node_id].append(chunk)
            self.by_path[chunk.path].append(chunk)
        self.names: dict[str, tuple[set[str], set[str]]] = {}
        for node in queries.data.nodes:
            if node.type in _SEEDABLE:
                self.names[node.id] = (
                    set(tokenize(node.label)), set(tokenize(node.path or "")))
        self.frequency = Counter(
            token for label, path in self.names.values() for token in label | path)
        edges = queries.data.edges
        self.handlers = {e.target for e in edges if e.type == EdgeType.HANDLES_EVENT}
        self.callers: dict[str, list[Edge]] = defaultdict(list)
        for edge in edges:
            if edge.type in _CALLER_TYPES and edge.status != Status.UNRESOLVED:
                self.callers[edge.target].append(edge)

    def _label(self, node_id: str) -> str:
        return self.queries.node(node_id).label

    def seeds(self, query: str) -> list[tuple[str, float, str]]:
        """Nodes whose names share words with the question."""
        terms = query_terms(query)
        about_ui = not _UI_WORDS.isdisjoint(terms)
        total = len(self.names) + 1
        scored = []
        for node_id, (label, path) in self.names.items():
            score, words = 0.0, []
            for term in terms:
                weight = 1.0 if term in label else 0.3 if term in path else 0.0
                if weight:
                    score += weight * math.log(1 + total / self.frequency[term])
                    words.append(term)
            # A path match alone is too weak to start from.
            if not any(term in label for term in words):
                continue
            # Words about the interface favour functions attached to UI events.
            if about_ui and node_id in self.handlers:
                score *= 1.5
            scored.append((score, node_id, words))
        scored.sort(key=lambda item: (-item[0], item[1]))
        if not scored:
            return []
        best = scored[0][0]
        return [(node_id, score / best, f"name matches {', '.join(words)}")
                for score, node_id, words in scored[:_MAX_SEEDS]]

    def _walk(self, seeds: list[tuple[str, float, str]]) -> list[_Visit]:
        """Best-first search: always expand the highest-scoring node next."""
        queue: list[tuple[float, int, _Visit]] = []
        counter = 0

        def push(visit: _Visit) -> None:
            nonlocal counter
            counter += 1
            heapq.heappush(queue, (-visit.score, counter, visit))

        for node_id, score, reason in seeds:
            push(_Visit(score, node_id, Status.VERIFIED, reason, 0, None))
        visited: dict[str, _Visit] = {}
        while queue and len(visited) < _MAX_NODES:
            visit = heapq.heappop(queue)[2]
            if visit.node_id in visited:
                continue
            visited[visit.node_id] = visit
            if visit.depth >= _MAX_DEPTH:
                continue
            for step in self.queries.moves(visit.node_id, include_unresolved=False):
                push(self._next(visit, step.to_node, step.edge, _HOP, "reached from"))
            if visit.depth == 0:  # also show who leads to a starting point
                for edge in self.callers.get(visit.node_id, [])[:20]:
                    push(self._next(visit, edge.source, edge, _BACKWARDS, "leads to"))
        return list(visited.values())

    def _next(
        self, visit: _Visit, node_id: str, edge: Edge, factor: float, verb: str
    ) -> _Visit:
        weight = factor * (_INFERRED if edge.status == Status.INFERRED else 1.0)
        reason = (f"{verb} {self._label(visit.node_id)} by {edge.type.value} "
                  f"({edge.status.value}, {edge.source_file}:{edge.line})")
        # A backwards step leaves the search at its limit: no chains of callers.
        depth = _MAX_DEPTH if verb == "leads to" else visit.depth + 1
        return _Visit(visit.score * weight, node_id,
                      _weakest(visit.status, edge.status), reason, depth, edge)

    def chunks_for(self, node: Node) -> list[Chunk]:
        if own := self.by_node.get(node.id):
            return own[:3]
        in_file = self.by_path.get(node.path or "", [])
        if node.type == NodeType.FILE:
            return in_file[:2]
        if node.line is None:
            return []
        # Nested too deeply for its own chunk: use the smallest one around it.
        around = [c for c in in_file if c.start_line <= node.line <= c.end_line]
        return sorted(around, key=lambda c: c.end_line - c.start_line)[:1]

    def search(
        self, seeds: list[tuple[str, float, str]], count: int
    ) -> tuple[list[GraphHit], list[Relationship]]:
        seeds = [s for s in seeds if s[0] in self.queries.graph]
        hits: dict[str, GraphHit] = {}
        visits = self._walk(seeds)  # already in descending score order
        for visit in visits:
            if len(hits) >= count:
                break
            for chunk in self.chunks_for(self.queries.node(visit.node_id)):
                if chunk.id not in hits and len(hits) < count:
                    hits[chunk.id] = GraphHit(
                        chunk.id, visit.score, visit.reason,
                        visit.status if visit.edge else None)
        return list(hits.values()), self._relationships(visits)

    def _relationships(self, visits: list[_Visit]) -> list[Relationship]:
        """How the visited nodes are connected, most relevant first."""
        reached = {visit.node_id for visit in visits}
        found: dict[str, Edge] = {}
        for visit in visits:
            if visit.edge is not None:
                found.setdefault(visit.edge.id, visit.edge)
            for step in self.queries.moves(visit.node_id, include_unresolved=False):
                if step.to_node in reached:
                    found.setdefault(step.edge.id, step.edge)
        return [
            Relationship(source=e.source, target=e.target, type=e.type, status=e.status,
                         source_file=e.source_file, line=e.line)
            for e in list(found.values())[:_MAX_RELATIONSHIPS]]
