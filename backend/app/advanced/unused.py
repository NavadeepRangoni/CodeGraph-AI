"""Code that nothing in the project appears to use.

Static analysis cannot prove that code is unused, so every result is a
candidate for a person to check.
"""

import re
from collections import Counter
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel

from app.analysis.models import FileAnalysis, ProjectAnalysis, Symbol
from app.graph.graph_queries import GraphQueries
from app.graph.models import EdgeType, NodeType

MAX_CANDIDATES = 200
_USES = frozenset({
    EdgeType.CALLS, EdgeType.HANDLES_EVENT, EdgeType.RENDERS, EdgeType.INHERITS,
})
_WORD = re.compile(r"[^\W\d][\w$]*|\$[\w$]*")
_ENTRY_NAMES = frozenset({"main", "constructor"})
_ENTRY_FILES = frozenset({
    "__main__", "__init__", "main", "index", "app", "manage", "setup",
    "conftest", "wsgi", "asgi",
})
_TEST_FOLDERS = frozenset({"test", "tests", "__tests__", "spec"})


class Candidate(BaseModel):
    node_id: str
    kind: str  # function, method, class or file
    name: str
    path: str
    line: int
    # "no_mention": the name appears nowhere else in the project's text.
    # "mentioned": no use was found, but the name does appear elsewhere.
    verdict: Literal["no_mention", "mentioned"]
    confidence: Literal["medium", "low"]
    reasons: list[str]


class UnusedReport(BaseModel):
    symbols: list[Candidate]
    files: list[Candidate]
    skipped: dict[str, int]  # why symbols were not considered
    truncated: bool
    notes: list[str]


def find_unused(
    queries: GraphQueries, analysis: ProjectAnalysis, sources: dict[str, str],
) -> UnusedReport:
    results = {f.path: f for f in analysis.files}
    words = {path: Counter(_WORD.findall(text)) for path, text in sources.items()}
    totals: Counter[str] = Counter()
    for counted in words.values():
        totals.update(counted)
    lines = {path: text.splitlines() for path, text in sources.items()}

    used = _used_ids(queries)
    symbols: list[Candidate] = []
    skipped: Counter[str] = Counter()
    for node in queries.data.nodes:
        if node.type not in (NodeType.FUNCTION, NodeType.CLASS) or node.path is None:
            continue
        result = results.get(node.path)
        symbol = _symbol(result, node.id.partition("::")[2], node.line)
        if result is None or symbol is None:
            continue
        if symbol.kind in ("interface", "enum", "type"):
            skipped["types (used without being called)"] += 1
            continue
        reason = _entry_reason(queries, node.id, symbol, result)
        if reason:
            skipped[reason] += 1
            continue
        if node.id in used:
            continue
        span = lines.get(node.path, [])[symbol.line - 1:symbol.end_line]
        inside = Counter(_WORD.findall("\n".join(span)))
        mentions = totals[symbol.name] - inside[symbol.name]
        reasons = ["no call, render, event binding or subclass was found"]
        confidence: Literal["medium", "low"] = "medium"
        if mentions > 0:
            reasons.append(f"the name '{symbol.name}' appears {mentions} more "
                           "time(s) elsewhere (this may be an import, a "
                           "reference, a comment or an unrelated name)")
            confidence = "low"
        if symbol.kind == "method":
            reasons.append("methods can be called through objects whose type "
                           "is only known at runtime")
            confidence = "low"
        if symbol.kind == "class":
            reasons.append("a class used only as a type or passed as a value is "
                           "not counted as a use")
        if _exported(result, symbol):
            reasons.append("it is exported, so code outside this project may use it")
            confidence = "low"
        symbols.append(Candidate(
            node_id=node.id, kind=symbol.kind, name=symbol.qualified_name,
            path=node.path, line=symbol.line,
            verdict="mentioned" if mentions > 0 else "no_mention",
            confidence=confidence, reasons=reasons))

    symbols.sort(key=lambda c: (c.confidence != "medium", c.verdict != "no_mention",
                                c.path, c.line))
    files = _unused_files(queries, results, sources, words, totals)
    truncated = len(symbols) > MAX_CANDIDATES or len(files) > MAX_CANDIDATES
    return UnusedReport(
        symbols=symbols[:MAX_CANDIDATES], files=files[:MAX_CANDIDATES],
        skipped=dict(skipped), truncated=truncated,
        notes=[
            "These are candidates, not proof. Check each one before deleting it.",
            "Frameworks, reflection, configuration files, scripts and other "
            "projects can use code in ways static analysis cannot see.",
            "Code used only by tests counts as used.",
        ])


def _symbol(
    result: FileAnalysis | None, qualified: str, line: int | None,
) -> Symbol | None:
    if result is None:
        return None
    named = [s for s in result.symbols if s.qualified_name == qualified]
    return next((s for s in named if s.line == line), named[0] if named else None)


def _is_test(path: str) -> bool:
    pure = PurePosixPath(path)
    name = pure.name.lower()
    return (bool(_TEST_FOLDERS & {part.lower() for part in pure.parts[:-1]})
            or name.startswith("test_") or ".test." in name or ".spec." in name
            or pure.stem.endswith(("_test", "Test", "Tests")))


def _entry_reason(
    queries: GraphQueries, node_id: str, symbol: Symbol, result: FileAnalysis,
) -> str | None:
    """Why something else is expected to call this symbol."""
    owner = symbol.qualified_name.split(".")[-2:-1]
    if (symbol.name in _ENTRY_NAMES or (symbol.name.startswith("__")
                                        and symbol.name.endswith("__"))
            or (owner and owner[0] == symbol.name)):
        return "entry points, constructors and special methods"
    if _is_test(result.path):
        return "test code"
    if symbol.decorators:
        return "decorated or annotated (a framework may register it)"
    if (any(route.handler == symbol.name or route.handler == symbol.qualified_name
            for route in result.routes)
            or any(edge.type == EdgeType.EXPOSES_API for *_, edge
                   in queries.graph.out_edges(node_id, data="data"))):
        return "request handlers"
    return None


def _used_ids(queries: GraphQueries) -> set[str]:
    """Nodes used from outside themselves. A class is used if a member is."""
    used: set[str] = set()
    for edge in queries.data.edges:
        if edge.type not in _USES:
            continue
        kind, _, rest = edge.target.partition(":")
        path, separator, qualified = rest.partition("::")
        if not separator:
            continue
        # The target itself, and every class that encloses it.
        parts = qualified.split(".")
        owners = [(edge.target, kind == "class")] + [
            (f"class:{path}::{'.'.join(parts[:size])}", True)
            for size in range(1, len(parts))]
        source = edge.source.partition("::")
        for owner, is_class in owners:
            name = owner.partition("::")[2]
            inside = edge.source == owner or (
                is_class and source[0].partition(":")[2] == path
                and source[2].startswith(f"{name}."))
            if not inside:
                used.add(owner)
    return used


def _exported(result: FileAnalysis, symbol: Symbol) -> bool:
    return any((e.local or e.name) == symbol.name for e in result.exports)


def _unused_files(
    queries: GraphQueries, results: dict[str, FileAnalysis], sources: dict[str, str],
    words: dict[str, Counter[str]], totals: Counter[str],
) -> list[Candidate]:
    used: set[str] = set()
    for edge in queries.data.edges:
        if edge.type not in _USES and edge.type not in (
                EdgeType.IMPORTS, EdgeType.CALLS_API):
            continue
        source, target = queries.node(edge.source), queries.node(edge.target)
        if target.path and source.path != target.path:
            used.add(target.path)

    candidates = []
    for path, result in sorted(results.items()):
        pure = PurePosixPath(path)
        text = sources.get(path, "")
        if (path in used or result.status == "failed" or _is_test(path)
                or pure.stem.lower() in _ENTRY_FILES or ".config." in pure.name
                or pure.name.endswith(".d.ts") or result.routes
                or "__main__" in text or "static void main" in text):
            continue
        if not text.strip():
            continue
        # Names such as "my-widget" count if all their words appear elsewhere.
        parts = _WORD.findall(pure.stem)
        mentioned = bool(parts) and all(
            totals[part] > words.get(path, Counter())[part] for part in parts)
        candidates.append(Candidate(
            node_id=f"file:{path}", kind="file", name=pure.name, path=path, line=1,
            verdict="mentioned" if mentioned else "no_mention", confidence="low",
            reasons=["no other file was found importing or using it",
                     "it may be run directly, or loaded by a tool or framework"]))
    return candidates
