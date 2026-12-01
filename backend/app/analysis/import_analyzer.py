"""Work out what each name refers to, respecting scopes.

This lets analyzers tell ``load()`` imported from torch apart from a parameter
or local function that happens to be called ``load``. When one name is given
two different meanings in the same scope, it is treated as unknown.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Value:
    kind: Literal["definition", "import", "instance", "literal", "unknown"]
    qualified: str = ""  # imported name, or imported constructor of an instance
    base_url: str = ""
    written: str = ""  # constructor of an instance, as written in this file


UNKNOWN = Value("unknown")
LITERAL = Value("literal")
DEFINITION = Value("definition")  # a function or class defined in this file
# A source is a ready value, or a function that works it out once imports exist.
Source = Value | Callable[[], Value]


class Scope:
    def __init__(self, parent: "Scope | None" = None, kind: str = "block") -> None:
        self.parent = parent
        self.kind = kind  # "module", "class", "function" or "block"
        self.sources: dict[str, list[Source]] = {}
        self._values: dict[str, Value] = {}

    def declare(self, name: str, source: Source | None = None) -> None:
        """Declare ``name``. ``None`` means "declared, no meaningful value yet"."""
        found = self.sources.setdefault(name, [])
        if source is not None and len(found) < 20:
            found.append(source)

    def value(self, name: str) -> Value:
        if name not in self._values:
            self._values[name] = UNKNOWN  # stops self-referencing loops
            found = {s() if callable(s) else s for s in self.sources.get(name, [])}
            self._values[name] = found.pop() if len(found) == 1 else UNKNOWN
        return self._values[name]

    def owner(self, name: str) -> "Scope | None":
        """The nearest scope, from here outwards, that declares ``name``."""
        scope: Scope | None = self
        first = True
        while scope is not None:
            # Names in a class body are not visible inside its methods.
            if name in scope.sources and (first or scope.kind != "class"):
                return scope
            scope, first = scope.parent, False
        return None

    def nearest(self, kind: str) -> "Scope | None":
        scope: Scope | None = self
        while scope is not None and scope.kind != kind:
            scope = scope.parent
        return scope


class Bindings:
    def __init__(self) -> None:
        self.root = Scope(kind="module")
        self.modules: set[str] = set()
        self._cache: dict[tuple[str, ...], str | None] = {}

    def add_module(self, module: str) -> None:
        self.modules.add(module)
        self._cache.clear()

    def lookup(self, name: str, scope: Scope) -> Value | None:
        """What ``name`` means here, or None if the file never declares it."""
        if name.startswith(("self.", "this.")):
            owner = scope.nearest("class")
            return owner.value(name) if owner and name in owner.sources else None
        owner = scope.owner(name)
        return owner.value(name) if owner else None

    def resolve(self, dotted: str, scope: Scope) -> str | None:
        """Expand the first segment through an import, or None."""
        head, separator, tail = dotted.partition(".")
        value = self.lookup(head, scope)
        if value is None or value.kind != "import":
            return None
        return value.qualified + separator + tail

    def instance(self, name: str, scope: Scope) -> str:
        """The imported constructor that built ``name``, or an empty string."""
        value = self.lookup(name, scope)
        return value.qualified if value and value.kind == "instance" else ""

    def describe(self, callee: str, scope: Scope) -> tuple[str | None, str | None]:
        """For ``callee``: what its first name means, and the receiver's type."""
        head = callee.split(".")[0].removesuffix("()")
        receiver = callee.rpartition(".")[0]
        if head in ("self", "this"):
            binding = "self"
        else:
            value = self.lookup(head, scope)
            binding = value.kind if value else None
        receiver_type = None
        if receiver.endswith("()"):  # Service().run
            inner = self.lookup(receiver[:-2].split(".")[0], scope)
            if inner and inner.kind in ("definition", "import"):
                if receiver[:-2].rpartition(".")[2][:1].isupper():
                    receiver_type = receiver[:-2]
        elif receiver:
            found = self.lookup(receiver, scope)
            if found and found.kind == "instance":
                receiver_type = found.written or None
        return binding, receiver_type

    def imports(self, *packages: str) -> str | None:
        """Return the first of ``packages`` that this file imports."""
        if packages not in self._cache:
            self._cache[packages] = next(
                (p for p in packages for m in self.modules
                 if m == p or m.startswith((p + ".", p + "/"))), None)
        return self._cache[packages]


def instance_table(scopes: list[Scope]) -> dict[str, str]:
    """Names that are built the same way everywhere they appear in the file."""
    table: dict[str, set[str]] = {}
    for scope in scopes:
        for name in scope.sources:
            value = scope.value(name)
            if value.kind == "instance" and (value.qualified or value.written):
                described = value.qualified or f"local:{value.written}"
                table.setdefault(name, set()).add(described)
    unique = [(n, v.pop()) for n, v in table.items() if len(v) == 1]
    return dict(unique[:3000])
