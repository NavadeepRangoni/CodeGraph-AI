"""Semantic, keyword, graph and hybrid retrieval over one project's index."""

from collections.abc import Callable
from dataclasses import dataclass

from app.rag.graph_retriever import GraphRetriever
from app.rag.keyword import KeywordIndex
from app.rag.models import Chunk, Hit, Method, Mode, SearchResult

# Reciprocal rank fusion: a result earns weight / (K + rank) from each method.
_K = 60
_WEIGHTS: dict[Method, float] = {"semantic": 1.0, "keyword": 0.7, "graph": 1.0}
_CANDIDATES = 30
_SEMANTIC_SEEDS = 3

# (text of the question, how many) -> [(chunk id, similarity)]
SemanticSearch = Callable[[str, int], list[tuple[str, float]]]


@dataclass(frozen=True)
class _Found:
    chunk_id: str
    score: float
    reason: str


class Retriever:
    def __init__(
        self, chunks: list[Chunk], keywords: KeywordIndex,
        graph: GraphRetriever, semantic: SemanticSearch,
    ) -> None:
        self.chunks = {chunk.id: chunk for chunk in chunks}
        self.keywords = keywords
        self.graph = graph
        self.semantic = semantic

    def search(self, query: str, mode: Mode, limit: int) -> SearchResult:
        result = SearchResult(query=query, mode=mode, hits=[])
        wanted = limit if mode != "hybrid" else max(limit, _CANDIDATES)
        ranked: dict[Method, list[_Found]] = {}
        similarity: dict[str, float] = {}
        statuses = {}
        if mode in ("semantic", "hybrid"):
            found = [(i, s) for i, s in self.semantic(query, wanted) if i in self.chunks]
            similarity = dict(found)
            ranked["semantic"] = [
                _Found(i, s, f"similar meaning (cosine {s:.2f})") for i, s in found]
        if mode in ("keyword", "hybrid"):
            ranked["keyword"] = [
                _Found(i, score, f"contains {', '.join(words)}")
                for i, score, words in self.keywords.search(query, wanted)]
        if mode in ("graph", "hybrid"):
            seeds = self.graph.seeds(query)
            # In hybrid mode the closest semantic matches are starting points too.
            known = {seed[0] for seed in seeds}
            for found_item in ranked.get("semantic", [])[:_SEMANTIC_SEEDS]:
                node_id = self.chunks[found_item.chunk_id].node_id
                if node_id not in known and not node_id.startswith("file:"):
                    known.add(node_id)
                    seeds.append((node_id, 0.5, "similar in meaning to the question"))
            hits, result.relationships = self.graph.search(seeds, wanted)
            ranked["graph"] = [_Found(h.chunk_id, h.score, h.reason) for h in hits]
            statuses = {h.chunk_id: h.path_status for h in hits}
            if not hits:
                result.warnings.append(
                    "No function, class, endpoint or file name matched the question, "
                    "so the graph added nothing.")

        scores: dict[str, float] = {}
        methods: dict[str, list[Method]] = {}
        reasons: dict[str, list[str]] = {}
        for method, items in ranked.items():
            for rank, item in enumerate(items, start=1):
                gain = _WEIGHTS[method] / (_K + rank) if mode == "hybrid" else item.score
                scores[item.chunk_id] = scores.get(item.chunk_id, 0.0) + gain
                methods.setdefault(item.chunk_id, []).append(method)
                reasons.setdefault(item.chunk_id, []).append(item.reason)
        best = sorted(scores, key=lambda i: (-scores[i], i))[:limit]
        result.hits = [
            Hit(chunk=self.chunks[i], score=round(scores[i], 6), found_by=methods[i],
                similarity=similarity.get(i), reasons=reasons[i],
                path_status=statuses.get(i))
            for i in best]
        return result
