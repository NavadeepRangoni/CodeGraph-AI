"""Answer questions about a project from retrieved evidence."""

import re
from typing import Protocol

from app.graph.graph_queries import GraphQueries
from app.graph.models import Edge, EdgeType, Node, NodeType, Status
from app.llm.context import build_context
from app.llm.grounding import check_answer
from app.llm.models import Answer, Highlight, Task
from app.llm.ollama_client import Completion, LLMStatus
from app.llm.prompts import SYSTEM, user_prompt
from app.rag.graph_retriever import GraphRetriever
from app.rag.models import Chunk, Mode
from app.services.rag_service import RagService

NOTICE = ("A language model wrote this answer and can be wrong. Check it against "
          "the sources. The flow list comes from static analysis, not the model.")
_WEAK_SIMILARITY = 0.2
_FLOW_DEPTH = 8
_STRUCTURE = (EdgeType.CONTAINS, EdgeType.DEFINES)
_CODE_NODES = (NodeType.FUNCTION, NodeType.CLASS, NodeType.API_ENDPOINT)
# Words in a question that call for a particular kind of relationship.
_TOPICS: tuple[tuple[tuple[str, ...], tuple[EdgeType, ...]], ...] = (
    (("database", "sql", "query"), (EdgeType.CONNECTS_TO_DATABASE,)),
    (("model", "pipeline", "predict", "training", "inference"),
     (EdgeType.LOADS_MODEL, EdgeType.USES_MODEL)),
    (("api", "endpoint", "request", "backend"), (EdgeType.CALLS_API, EdgeType.EXPOSES_API)),
)


class UnsupportedNodeError(Exception):
    pass


class LanguageModel(Protocol):
    context_tokens: int
    answer_tokens: int

    def status(self) -> LLMStatus: ...

    def chat(self, system: str, user: str) -> Completion: ...


class LLMService:
    def __init__(self, rag: RagService, model: LanguageModel) -> None:
        self.rag = rag
        self.model = model
        self.max_chars = rag.settings.max_context_chars

    def ask(
        self, project_id: str, question: str, mode: Mode, limit: int, preview: bool
    ) -> Answer:
        found = self.rag.search(project_id, question, mode, limit)
        chunks, graph = self.rag.evidence(project_id)
        queries = graph.queries
        by_id = {edge.id: edge for edge in queries.data.edges}
        keys = {(e.source, e.target, e.type, e.status): e for e in by_id.values()}
        edges = [keys[(r.source, r.target, r.type, r.status)]
                 for r in found.relationships
                 if (r.source, r.target, r.type, r.status) in keys]
        selected = [hit.chunk for hit in found.hits]

        words = {w.removesuffix("s") for w in re.findall(r"[a-z]+", question.lower())}
        for triggers, types in _TOPICS:
            if words.isdisjoint(triggers):
                continue
            topic = [e for e in queries.data.edges
                     if e.type in types and e.status != Status.UNRESOLVED][:10]
            edges.extend(topic)
            for edge in topic:
                selected.extend(graph.chunks_for(queries.node(edge.source))[:1])

        warnings = list(found.warnings)
        similarities = [h.similarity for h in found.hits if h.similarity is not None]
        if similarities and max(similarities) < _WEAK_SIMILARITY and not edges \
                and not any("keyword" in h.found_by for h in found.hits):
            warnings.append("Only weakly related code was found; the answer may be off topic.")
        return self._answer("question", question, selected, edges, queries,
                            preview, warnings)

    def explain(self, project_id: str, node_id: str, preview: bool) -> Answer:
        """Explain one file, class, function or endpoint."""
        chunks, graph = self.rag.evidence(project_id)
        queries = graph.queries
        node = queries.node(node_id)
        if node.type != NodeType.FILE and node.type not in _CODE_NODES:
            raise UnsupportedNodeError(node.type.value)
        edges: list[Edge] = []
        selected: list[Chunk] = []
        if node.type == NodeType.FILE:
            task: Task = "file"
            selected = [c for c in chunks if c.path == node.path]
            members = set(self._members(queries, node))
            edges = sorted(
                (e for e in queries.data.edges
                 if e.status != Status.UNRESOLVED and e.type not in _STRUCTURE
                 and (e.source in members or e.target in members)),
                # Behaviour first: imports must not crowd it out.
                key=lambda e: e.type == EdgeType.IMPORTS)
        else:
            task = "function"
            selected = graph.chunks_for(node)
            if node.type == NodeType.CLASS:
                prefix = f"function:{node.path}::{node_id.split('::', 1)[-1]}."
                selected += [c for c in chunks if c.node_id.startswith(prefix)]
            trace = queries.flow(node_id, _FLOW_DEPTH, include_unresolved=False)
            edges = [step.edge for step in trace.steps]
            for step in trace.steps:
                selected.extend(graph.chunks_for(queries.node(step.to_node))[:2])
        question = f"Explain {node.label}" + (f" in {node.path}" if node.path else "")
        return self._answer(task, question, selected, edges, queries, preview, [])

    def connection(
        self, project_id: str, source: str, target: str, preview: bool
    ) -> Answer:
        """Explain links that exist in the graph. Without any, no model is asked."""
        _, graph = self.rag.evidence(project_id)
        queries = graph.queries
        first, second = queries.node(source), queries.node(target)
        sides = [self._members(queries, first), self._members(queries, second)]
        edges: list[Edge] = []
        for start, end in ((0, 1), (1, 0)):
            path = queries.path_between(sides[start], sides[end])
            if path.found and path.steps:
                edges = [step.edge for step in path.steps]
                if start == 1:
                    first, second = second, first
                break
        if NodeType.FILE in (first.type, second.type):
            # Files are also linked directly, for example by an import.
            one, two = set(sides[0]), set(sides[1])
            edges += [
                e for e in queries.data.edges
                if e.status != Status.UNRESOLVED and e.type not in _STRUCTURE
                and ((e.source in one and e.target in two)
                     or (e.source in two and e.target in one))]
        question = f"How is {first.label} connected to {second.label}?"
        if not edges:
            return Answer(
                task="connection", question=question, answer=None, warnings=[
                    "The graph shows no relationship or path between these two in "
                    "either direction. That does not prove none exists."])
        selected: list[Chunk] = []
        for edge in edges:
            for end in (edge.source, edge.target):
                selected.extend(graph.chunks_for(queries.node(end))[:2])
        return self._answer("connection", question, selected, edges, queries, preview, [])

    @staticmethod
    def _members(queries: GraphQueries, node: Node) -> list[str]:
        """A file stands for itself and everything defined in it."""
        if node.type != NodeType.FILE:
            return [node.id]
        return [node.id] + [
            n.id for n in queries.data.nodes
            if n.path == node.path and n.type in _CODE_NODES]

    def _answer(
        self, task: Task, question: str, chunks: list[Chunk], edges: list[Edge],
        queries: GraphQueries, preview: bool, warnings: list[str],
    ) -> Answer:
        context = build_context(chunks, edges, queries.node, self.max_chars)
        highlight = Highlight(
            node_ids=sorted({s.node_id for s in context.sources}
                            | {s.from_node for s in context.flow}
                            | {s.to_node for s in context.flow}),
            edge_ids=[s.edge_id for s in context.flow])
        result = Answer(
            task=task, question=question, answer=None, sources=context.sources,
            flow=context.flow, highlight=highlight, warnings=warnings)
        if context.left_out:
            result.warnings.append(
                f"{context.left_out} pieces of code did not fit and were not shown "
                "to the model.")
        if not context.sources:
            result.warnings.append("No relevant code was found, so no model was asked.")
            return result
        if preview:
            return result
        completion = self.model.chat(SYSTEM, user_prompt(task, question, context))
        check = check_answer(completion.text, context, question)
        result.answer = completion.text
        result.model = completion.model
        result.grounding = check.grounding
        result.cited = check.cited
        result.warnings.extend(check.warnings)
        if completion.cut_off:
            result.warnings.append("The answer was cut off at the length limit.")
        limit = self.model.context_tokens - self.model.answer_tokens
        if completion.prompt_tokens and completion.prompt_tokens >= limit:
            result.warnings.append(
                "The evidence may not have fit the model's context window.")
        result.warnings.append(NOTICE)
        return result
