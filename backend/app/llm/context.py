"""Choose and number the evidence given to the model."""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

from app.graph.models import Edge, EdgeType, Node
from app.llm.models import FlowStep, Source
from app.rag.models import Chunk

MAX_FLOW_STEPS = 30
MAX_FLOW_CHARS = 4000


@dataclass(frozen=True)
class Context:
    sources: list[Source]
    flow: list[FlowStep]
    left_out: int  # pieces of code that did not fit


def describe(node: Node) -> str:
    """A label that stays unambiguous when several things share a name."""
    if node.path and node.type.value in ("function", "class"):
        name = node.id.split("::", 1)[-1]
        return f"{name} ({node.path})"
    if node.type.value in ("database", "ml_model", "external"):
        return f"{node.type.value} {node.label}"
    return node.label


def _direction(edge: Edge) -> tuple[str, str]:
    """The way behaviour moves. A request reaches an endpoint, then its handler."""
    if edge.type == EdgeType.EXPOSES_API:
        return edge.target, edge.source
    return edge.source, edge.target


def order_flow(edges: list[Edge]) -> list[Edge]:
    """Arrange relationships so that chains read from their beginning."""
    unique = list({edge.id: edge for edge in edges}.values())
    outgoing: dict[str, list[Edge]] = defaultdict(list)
    targets = set()
    for edge in unique:
        start, end = _direction(edge)
        outgoing[start].append(edge)
        targets.add(end)
    for found in outgoing.values():
        found.sort(key=lambda e: (e.line or 0, e.id))
    # Start where nothing leads in; the second pass covers pure cycles.
    starts = sorted(n for n in outgoing if n not in targets) + sorted(outgoing)
    ordered: list[Edge] = []
    expanded: set[str] = set()
    for start in starts:
        stack = list(reversed(outgoing.get(start, []))) if start not in expanded else []
        expanded.add(start)
        while stack:
            edge = stack.pop()
            ordered.append(edge)
            end = _direction(edge)[1]
            if end not in expanded:
                expanded.add(end)
                stack.extend(reversed(outgoing.get(end, [])))
    return ordered


def build_context(
    chunks: list[Chunk], edges: list[Edge], node: Callable[[str], Node],
    max_chars: int,
) -> Context:
    """``chunks`` and ``edges`` arrive most relevant first."""
    flow: list[FlowStep] = []
    used = 0
    chosen_edges = list({e.id: e for e in edges}.values())[:MAX_FLOW_STEPS]
    for edge in order_flow(chosen_edges):
        start, end = _direction(edge)
        step = FlowStep(
            id=f"R{len(flow) + 1}", from_node=start, from_label=describe(node(start)),
            to_node=end, to_label=describe(node(end)), type=edge.type,
            status=edge.status, source_file=edge.source_file, line=edge.line,
            edge_id=edge.id)
        size = len(step.from_label) + len(step.to_label) + 80
        if used + size > min(MAX_FLOW_CHARS, max_chars // 2):
            break
        used += size
        flow.append(step)

    selected: list[Chunk] = []
    seen: set[str] = set()
    left_out = 0
    for chunk in chunks:
        if chunk.id in seen:
            continue
        seen.add(chunk.id)
        # Line numbers and the heading add to the size of the text.
        size = len(chunk.text) + 6 * (chunk.text.count("\n") + 1) + len(chunk.path) + 60
        if used + size > max_chars:
            left_out += 1
            continue
        used += size
        selected.append(chunk)

    # Present code in the order the flow visits it; the rest keeps its ranking.
    position: dict[str, int] = {}
    for index, step in enumerate(flow):
        position.setdefault(step.from_node, 2 * index)
        position.setdefault(step.to_node, 2 * index + 1)
    selected.sort(key=lambda c: position.get(c.node_id, len(flow) * 2))
    sources = [
        Source(id=f"S{number}", path=c.path, start_line=c.start_line,
               end_line=c.end_line, symbol=c.symbol, node_id=c.node_id, text=c.text)
        for number, c in enumerate(selected, start=1)
    ]
    return Context(sources, flow, left_out)
