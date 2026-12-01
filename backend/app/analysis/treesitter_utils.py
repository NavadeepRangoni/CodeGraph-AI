"""Small helpers over Tree-sitter syntax trees."""

from collections.abc import Iterator

from tree_sitter import Language, Node, Parser

from app.analysis.collector import clip
from app.analysis.models import FileAnalysis

MAX_ERRORS = 5
MAX_NODE_BYTES = 4000


def parse(source: str, language: Language) -> Node:
    return Parser(language).parse(source.encode("utf-8", "replace")).root_node


def raw(node: Node | None) -> str:
    """Complete source text of a small node. Oversized nodes give "…".

    The size is checked first because reading ``node.text`` copies the whole
    subtree, which is very slow when repeated on deeply nested code.
    """
    if node is None:
        return ""
    if node.end_byte - node.start_byte > MAX_NODE_BYTES:
        return "…"
    return (node.text or b"").decode("utf-8", "replace")


def text(node: Node | None) -> str:
    """Source text of a node, clipped. Safe to call with None."""
    return clip(raw(node))


def line(node: Node) -> int:
    return node.start_point[0] + 1


def end_line(node: Node) -> int:
    return node.end_point[0] + 1


def descendants(root: Node) -> Iterator[Node]:
    """Every named node, in source order, without recursion."""
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(reversed(node.named_children))


def child_of_type(node: Node, *types: str) -> Node | None:
    return next((child for child in node.named_children if child.type in types), None)


def record_errors(root: Node, result: FileAnalysis) -> None:
    """Tree-sitter recovers from mistakes; report where it had to."""
    if not root.has_error:
        return
    result.status = "partial"
    stack = [root]
    while stack and len(result.errors) < MAX_ERRORS:
        node = stack.pop()
        if node.is_error or node.is_missing:
            problem = f"missing '{node.type}'" if node.is_missing else "syntax error"
            result.errors.append(f"Line {line(node)}: {problem}")
            continue
        stack.extend(c for c in reversed(node.children) if c.has_error or c.is_missing)
