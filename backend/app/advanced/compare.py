"""What differs between two analysed projects (for example two versions)."""

from pydantic import BaseModel

from app.graph.models import EdgeType, Graph, NodeType, Status

MAX_ITEMS = 300
_SYMBOLS = (NodeType.FUNCTION, NodeType.CLASS)
_STRENGTH = {Status.INFERRED: 0, Status.VERIFIED: 1}


class Side(BaseModel):
    """One project's facts, as the comparison needs them."""

    id: str
    name: str
    hashes: dict[str, str]  # path -> hash of the file's content
    graph: Graph


class Changes(BaseModel):
    added: list[str]
    removed: list[str]
    added_count: int
    removed_count: int


class Dependency(BaseModel):
    source: str
    type: EdgeType
    target: str
    status: Status


class StatusChange(BaseModel):
    source: str
    type: EdgeType
    target: str
    before: Status
    after: Status


class Comparison(BaseModel):
    base_id: str
    base_name: str
    other_id: str
    other_name: str
    stripped: dict[str, str]  # "base"/"other" -> top folder ignored when matching
    files: Changes
    changed_files: list[str]
    changed_count: int
    unchanged_count: int
    symbols: Changes
    endpoints: Changes
    dependencies_added: list[Dependency]
    dependencies_removed: list[Dependency]
    dependencies_added_count: int
    dependencies_removed_count: int
    status_changes: list[StatusChange]
    notes: list[str]


def _top_folder(paths: list[str]) -> str:
    """The single folder holding every file, or an empty string."""
    if not paths or any("/" not in p for p in paths):
        return ""
    tops = {p.split("/", 1)[0] for p in paths}
    return f"{tops.pop()}/" if len(tops) == 1 else ""


def _align(base: Side, other: Side) -> tuple[str, str]:
    """Which top folders to ignore so that the most files line up."""
    tops = _top_folder(list(base.hashes)), _top_folder(list(other.hashes))
    options = [("", "")]
    options += [(tops[0], "")] if tops[0] else []
    options += [("", tops[1])] if tops[1] else []
    options += [tops] if all(tops) else []

    def overlap(option: tuple[str, str]) -> int:
        left = {p.removeprefix(option[0]) for p in base.hashes}
        right = {p.removeprefix(option[1]) for p in other.hashes}
        return len(left & right)

    return max(options, key=overlap)  # the first (fewest changes) wins a tie


def _keys(graph: Graph, prefix: str) -> dict[str, str]:
    """Node id -> a name that is the same in both versions of a project."""
    keys: dict[str, str] = {}
    for node in graph.nodes:
        key = node.id
        if node.type == NodeType.API_ENDPOINT:
            key = node.id.rsplit("@", 1)[0]  # method and path, not file and line
        elif node.path is not None:
            relative = node.path.removeprefix(prefix)
            key = node.id.replace(node.path, relative, 1)
        elif node.type == NodeType.ML_MODEL and prefix:
            key = node.id.replace(f"model:{prefix}", "model:", 1)
            head, _, line = key.rpartition(":")
            if line.isdigit():
                key = head  # a model identified only by where it was loaded
        keys[node.id] = key
    return keys


def _dependencies(graph: Graph, keys: dict[str, str]) -> dict[tuple, Status]:
    found: dict[tuple, Status] = {}
    for edge in graph.edges:
        if (edge.type in (EdgeType.CONTAINS, EdgeType.DEFINES)
                or edge.status == Status.UNRESOLVED):
            continue
        key = (keys[edge.source], edge.type, keys[edge.target])
        if key not in found or _STRENGTH[edge.status] > _STRENGTH[found[key]]:
            found[key] = edge.status
    return found


def _changes(before: set[str], after: set[str]) -> Changes:
    added, removed = sorted(after - before), sorted(before - after)
    return Changes(added=added[:MAX_ITEMS], removed=removed[:MAX_ITEMS],
                   added_count=len(added), removed_count=len(removed))


def compare_projects(base: Side, other: Side) -> Comparison:
    prefixes = _align(base, other)
    hashes, keys, dependencies = [], [], []
    for side, prefix in zip((base, other), prefixes):
        hashes.append({p.removeprefix(prefix): h for p, h in side.hashes.items()})
        keys.append(_keys(side.graph, prefix))
        dependencies.append(_dependencies(side.graph, keys[-1]))

    def of_type(index: int, types: tuple[NodeType, ...]) -> set[str]:
        graph = (base, other)[index].graph
        return {keys[index][n.id] for n in graph.nodes if n.type in types}

    shared = hashes[0].keys() & hashes[1].keys()
    changed = sorted(p for p in shared if hashes[0][p] != hashes[1][p])
    before, after = dependencies
    order = (lambda k: (k[0], k[1].value, k[2]))
    added = sorted(after.keys() - before.keys(), key=order)
    removed = sorted(before.keys() - after.keys(), key=order)
    status_changes = [
        StatusChange(source=k[0], type=k[1], target=k[2],
                     before=before[k], after=after[k])
        for k in sorted(before.keys() & after.keys(), key=order)
        if before[k] != after[k]]

    def listed(items: list[tuple], statuses: dict[tuple, Status]) -> list[Dependency]:
        return [Dependency(source=k[0], type=k[1], target=k[2], status=statuses[k])
                for k in items[:MAX_ITEMS]]

    notes = [
        "Files are compared by relative path and content. A renamed or moved "
        "file appears as one removed and one added.",
        "Dependencies come from static analysis; unresolved ones are left out.",
    ]
    if not shared:
        notes.insert(0, "No file path exists in both projects. Check that they "
                        "are versions of the same code.")
    return Comparison(
        base_id=base.id, base_name=base.name, other_id=other.id,
        other_name=other.name,
        stripped={name: p for name, p in zip(("base", "other"), prefixes) if p},
        files=_changes(set(hashes[0]), set(hashes[1])),
        changed_files=changed[:MAX_ITEMS], changed_count=len(changed),
        unchanged_count=len(shared) - len(changed),
        symbols=_changes(of_type(0, _SYMBOLS), of_type(1, _SYMBOLS)),
        endpoints=_changes(of_type(0, (NodeType.API_ENDPOINT,)),
                           of_type(1, (NodeType.API_ENDPOINT,))),
        dependencies_added=listed(added, after),
        dependencies_removed=listed(removed, before),
        dependencies_added_count=len(added),
        dependencies_removed_count=len(removed),
        status_changes=status_changes[:MAX_ITEMS], notes=notes)
