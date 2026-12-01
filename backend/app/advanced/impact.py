"""What may be affected if one file, class, function or endpoint changes.

The graph is walked backwards: from the changed node to everything that
depends on it. The result lists possibilities found in the code, not proof
that something will break.
"""

from collections import deque

from pydantic import BaseModel

from app.graph.graph_queries import GraphQueries
from app.graph.models import Edge, EdgeType, Node, NodeType, Status

MAX_AFFECTED = 500
# For these, the edge's source depends on its target.
_FORWARD = frozenset({
    EdgeType.CALLS, EdgeType.CALLS_API, EdgeType.HANDLES_EVENT, EdgeType.RENDERS,
    EdgeType.INHERITS, EdgeType.CONNECTS_TO_DATABASE, EdgeType.LOADS_MODEL,
    EdgeType.USES_MODEL,
})
_MEMBERS = (NodeType.FUNCTION, NodeType.CLASS, NodeType.API_ENDPOINT)
IMPACT_TYPES = frozenset({
    NodeType.FILE, NodeType.FUNCTION, NodeType.CLASS, NodeType.API_ENDPOINT,
    NodeType.DATABASE, NodeType.ML_MODEL, NodeType.EXTERNAL,
})


class UnsupportedImpactError(Exception):
    pass


class Affected(BaseModel):
    node: Node
    depth: int  # number of relationships between this node and the change
    status: Status  # the weakest relationship on the strongest route found
    depends_on: str  # the next node toward the change
    edge: Edge


class AffectedFile(BaseModel):
    path: str
    status: Status  # VERIFIED if at least one verified route reaches the file
    count: int


class Impact(BaseModel):
    node: Node
    members: list[str]  # node ids treated as part of the change
    affected: list[Affected]
    files: list[AffectedFile]
    endpoints: list[str]
    # Files that import the changed symbol's file. Context only.
    importing_files: list[str]
    unresolved_mentions: int
    truncated: bool
    notes: list[str]


def analyze_impact(queries: GraphQueries, node_id: str) -> Impact:
    node = queries.node(node_id)
    if node.type not in IMPACT_TYPES:
        raise UnsupportedImpactError(node_id)
    members = _members(queries, node)
    changed = {node.id, *members}

    # IMPORTS only says "this file needs that file". It is followed when the
    # whole file is the change, not when a single symbol is.
    followed = set(_FORWARD)
    if node.type in (NodeType.FILE, NodeType.EXTERNAL):
        followed.add(EdgeType.IMPORTS)

    found: dict[str, Affected] = {}
    truncated = False
    # Verified routes first, so a weaker route never replaces a stronger one.
    for allowed in ({Status.VERIFIED}, {Status.VERIFIED, Status.INFERRED}):
        status = Status.VERIFIED if len(allowed) == 1 else Status.INFERRED
        seen = set(changed)
        queue: deque[tuple[str, int]] = deque((n, 0) for n in sorted(changed))
        while queue:
            current, depth = queue.popleft()
            for dependent, edge in _dependents(queries, current, followed, allowed):
                if dependent in seen:
                    continue
                seen.add(dependent)
                queue.append((dependent, depth + 1))
                if dependent in found:
                    continue
                if len(found) >= MAX_AFFECTED:
                    truncated = True
                    continue
                found[dependent] = Affected(
                    node=queries.node(dependent), depth=depth + 1, status=status,
                    depends_on=current, edge=edge)

    order = {Status.VERIFIED: 0, Status.INFERRED: 1}
    affected = sorted(found.values(),
                      key=lambda a: (order[a.status], a.depth, a.node.id))
    files: dict[str, AffectedFile] = {}
    for item in affected:
        path = item.node.path
        if path is None or path == node.path:
            continue
        entry = files.setdefault(
            path, AffectedFile(path=path, status=item.status, count=0))
        entry.count += 1

    importing: list[str] = []
    if node.type in _MEMBERS and node.path:
        importing = sorted({
            source.removeprefix("file:")
            for source, _, edge in queries.graph.in_edges(f"file:{node.path}", data="data")
            if edge.type == EdgeType.IMPORTS and edge.status != Status.UNRESOLVED})

    unresolved = _unresolved_mentions(queries, node)
    notes = [
        "These parts depend on the change according to the code that was read. "
        "They may be affected; it is not proof that they will break.",
        "Calls made through reflection, dependency injection, configuration or "
        "outside this project cannot be seen.",
    ]
    if unresolved:
        notes.append(
            f"{unresolved} unresolved reference(s) use a similar name and might "
            "also depend on it. They are not included.")
    if not affected:
        notes.append("No dependent was found. This does not prove that nothing "
                     "uses it.")
    return Impact(
        node=node, members=sorted(members), affected=affected,
        files=sorted(files.values(), key=lambda f: (order[f.status], f.path)),
        endpoints=[a.node.id for a in affected if a.node.type == NodeType.API_ENDPOINT],
        importing_files=importing, unresolved_mentions=unresolved,
        truncated=truncated, notes=notes)


def _members(queries: GraphQueries, node: Node) -> set[str]:
    """The nodes that change together with this one."""
    if node.type == NodeType.FILE:
        return {n.id for n in queries.data.nodes
                if n.type in _MEMBERS and n.path == node.path}
    if node.type in (NodeType.CLASS, NodeType.FUNCTION):
        _, _, qualified = node.id.partition("::")
        prefix = f"{qualified}."
        return {n.id for n in queries.data.nodes
                if n.type in _MEMBERS and n.path == node.path
                and n.id.partition("::")[2].startswith(prefix)}
    return set()


def _dependents(
    queries: GraphQueries, node_id: str, followed: set[EdgeType], allowed: set[Status],
) -> list[tuple[str, Edge]]:
    result = [
        (source, edge)
        for source, _, edge in queries.graph.in_edges(node_id, data="data")
        if edge.type in followed and edge.status in allowed
    ]
    # "handler EXPOSES_API endpoint": the endpoint depends on its handler.
    result += [
        (target, edge)
        for _, target, edge in queries.graph.out_edges(node_id, data="data")
        if edge.type == EdgeType.EXPOSES_API and edge.status in allowed
    ]
    return sorted(result, key=lambda item: (item[0], item[1].line or 0))


def _unresolved_mentions(queries: GraphQueries, node: Node) -> int:
    if node.type not in (NodeType.FUNCTION, NodeType.CLASS):
        return 0
    name = node.label.split(".")[-1]
    return sum(
        edge.occurrences for edge in queries.data.edges
        if edge.status == Status.UNRESOLVED
        and queries.node(edge.target).label.split(".")[-1] == name)
