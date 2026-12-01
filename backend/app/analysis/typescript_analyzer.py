"""TypeScript and TSX analysis: the JavaScript rules plus type syntax."""

import tree_sitter_typescript
from tree_sitter import Language, Node

from app.analysis.javascript_analyzer import JavaScriptFile, callee_name
from app.analysis.models import FileAnalysis
from app.analysis.treesitter_utils import child_of_type, text

TYPESCRIPT = Language(tree_sitter_typescript.language_typescript())
TSX = Language(tree_sitter_typescript.language_tsx())


class TypeScriptFile(JavaScriptFile):
    def heritage(self, node: Node) -> tuple[list[str], list[str]]:
        """TypeScript separates ``extends`` from ``implements``."""
        heritage = child_of_type(node, "class_heritage")
        if heritage is None:
            return [], []
        bases: list[str] = []
        implements: list[str] = []
        for clause in heritage.named_children:
            if clause.type == "extends_clause":
                bases += [callee_name(v) for v in clause.children_by_field_name("value")]
            elif clause.type == "implements_clause":
                implements += [
                    text(c.child_by_field_name("name") or c) for c in clause.named_children
                ]
        return bases, implements


def analyze_typescript(path: str, source: str) -> FileAnalysis:
    grammar = TSX if path.lower().endswith(".tsx") else TYPESCRIPT
    return TypeScriptFile(path, "TypeScript").run(source, grammar)
