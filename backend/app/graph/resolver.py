"""Work out which definition a name in one file refers to.

Every answer states how it was reached. ``VERIFIED`` is used only when the
source spells the link out (a local definition or an explicit import).
Anything that relies on an assumption is ``INFERRED``; the rest is
``UNRESOLVED``.
"""

import posixpath
import sys
from collections import defaultdict
from collections.abc import Callable, Hashable
from dataclasses import dataclass, replace
from typing import Literal

from app.analysis.models import Confidence, FileAnalysis, ImportRef, Symbol
from app.graph.models import Status

CLASS_KINDS = frozenset({"class", "interface", "enum", "type"})
_JS_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
_MAX_HOPS = 5
_RANK = {"high": 2, "medium": 1, "low": 0}


@dataclass(frozen=True)
class Target:
    kind: Literal["symbol", "file", "external", "unresolved", "ignored"]
    path: str = ""
    symbol: Symbol | None = None
    status: Status = Status.VERIFIED
    confidence: Confidence = "high"
    basis: str = ""
    name: str = ""  # external or unresolved name
    candidates: tuple[str, ...] = ()


IGNORED = Target("ignored")
_SCRIPTS = frozenset({"JavaScript", "TypeScript"})
# Total re-export and inheritance steps allowed per project, so that tangled
# (or deliberately hostile) code cannot make the build run for hours.
STEP_BUDGET = 200_000


def external(name: str, basis: str = "imported from outside the project") -> Target:
    return Target("external", name=name, basis=basis)


def unresolved(name: str, basis: str, candidates: tuple[str, ...] = ()) -> Target:
    return Target("unresolved", name=name, basis=basis, candidates=candidates,
                  status=Status.UNRESOLVED, confidence="low")


def weaken(target: Target, status: Status, confidence: Confidence, why: str = "") -> Target:
    """Combine a result with an earlier, possibly weaker, step."""
    if target.kind not in ("symbol", "file"):
        return target
    order = [Status.VERIFIED, Status.INFERRED, Status.UNRESOLVED]
    basis = f"{why}; {target.basis}" if why else target.basis
    return replace(
        target, basis=basis, status=max(status, target.status, key=order.index),
        confidence=min(confidence, target.confidence, key=_RANK.__getitem__))


class Resolver:
    def __init__(self, files: list[FileAnalysis], all_paths: list[str]) -> None:
        self.files = {f.path: f for f in files}
        self.paths = set(all_paths) | set(self.files)
        self.symbols: dict[str, dict[str, Symbol]] = {}
        self.callables: dict[str, list[str]] = defaultdict(list)  # name -> places
        self.imports: dict[str, dict[str, list[tuple[ImportRef, str]]]] = {}
        self.by_suffix: dict[str, list[str]] = defaultdict(list)
        for path in sorted(self.paths):
            parts = path.split("/")
            for start in range(max(0, len(parts) - 12), len(parts)):
                self.by_suffix["/".join(parts[start:])].append(path)
        # Script definitions whose name occurs twice, e.g. in two blocks or as
        # an object-literal method: a plain name cannot tell them apart.
        self.duplicates: set[tuple[str, str]] = set()
        for result in files:
            table = self.symbols[result.path] = {}
            for symbol in result.symbols:
                first = table.setdefault(symbol.qualified_name, symbol)
                if first is not symbol and result.language in _SCRIPTS:
                    self.duplicates.add((result.path, symbol.qualified_name))
                if symbol.kind in ("function", "method", "class"):
                    places = self.callables[symbol.name]
                    if len(places) < 10:
                        places.append(f"{result.path}:{symbol.qualified_name}")
            names = self.imports[result.path] = defaultdict(list)
            for ref in result.imports:
                if ref.reexport:
                    continue
                for item in ref.names:
                    if result.language == "Python" and item.name == "*":
                        if item.alias is None and ref.module and not ref.level:
                            # "import a.b" binds "a"; "from m import *" binds nothing.
                            local = ref.module.split(".")[0]
                        else:
                            local = item.alias or ""
                    else:
                        local = item.alias or item.name
                    if local and local != "*":
                        names[local].append((ref, item.name))
        self._module_cache: dict[tuple, Target] = {}
        self._cache: dict[Hashable, Target | None] = {}
        self.steps = 0
        self.exports = {
            f.path: {e.name: e for e in reversed(f.exports)} for f in files}
        self.reexports = {f.path: [r for r in f.imports if r.reexport] for f in files}
        # Names this file imports from more than one place (in different scopes).
        self.ambiguous = {
            path: {
                local for local, found in table.items()
                if len({(r.module, r.level, n) for r, n in found}) > 1
                and not all(n == "*" and r.names[0].alias is None for r, n in found)
            }
            for path, table in self.imports.items()
        }
        self.classes = {
            f.path: {s.name: s for s in reversed(f.symbols) if s.kind in CLASS_KINDS}
            for f in files}

    def _cached(
        self, key: Hashable, compute: Callable[[], Target | None],
        pending: Target | None,
    ) -> Target | None:
        """Compute once. ``pending`` is the answer while computing (cycles)."""
        if key not in self._cache:
            self.steps += 1
            if self.steps > STEP_BUDGET:
                return pending
            self._cache[key] = pending
            self._cache[key] = compute()
        return self._cache[key]

    # ---- modules -------------------------------------------------------------

    def module(self, path: str, ref: ImportRef, name: str) -> tuple[Target, list[str]]:
        """Find the file behind an import. Returns it with the remaining members."""
        language = self.files[path].language
        if language == "Python":
            return self._python_module(path, ref, name)
        if language == "Java":
            return self._java_module(ref, name), []
        members = [] if name == "*" else [name]
        return self.script_module(path, ref.module), members

    def _python_module(self, path: str, ref: ImportRef, name: str) -> tuple[Target, list[str]]:
        plain = name == "*"
        base_parts = [p for p in ref.module.split(".") if p]
        # "from package import module" may name a file rather than a symbol.
        if not plain:
            deeper = self.python_file(path, ref.level, [*base_parts, name])
            if deeper.kind == "file":
                return deeper, []
        found = self.python_file(path, ref.level, base_parts)
        return found, [] if plain else [name]

    def python_file(self, path: str, level: int, parts: list[str]) -> Target:
        key = (posixpath.dirname(path), level, tuple(parts))
        if key not in self._module_cache:
            self._module_cache[key] = self._find_python(posixpath.dirname(path), level, parts)
        return self._module_cache[key]

    def _first(self, stem: str) -> str | None:
        options = ((f"{stem}.py", f"{stem}/__init__.py", f"{stem}.pyi") if stem
                   else ("__init__.py",))
        return next((o for o in options if o in self.paths), None)

    def _find_python(self, folder: str, level: int, parts: list[str]) -> Target:
        dotted = "." * level + ".".join(parts)
        if level:
            base = folder.split("/") if folder else []
            if level - 1 > len(base):
                return unresolved(dotted, "relative import goes above the project")
            base = base[: len(base) - (level - 1)]
            found = self._first("/".join([*base, *parts]))
            if found:
                return Target("file", found, basis=f"relative import '{dotted}'")
            return unresolved(dotted, "relative import has no matching file")
        if not parts:
            return unresolved(dotted, "empty module name")
        relative = "/".join(parts)
        ancestors = folder.split("/") if folder else []
        roots = [folder, ""] + ["/".join(ancestors[:i]) for i in range(len(ancestors) - 1, 0, -1)]
        for index, root in enumerate(roots[:14]):
            found = self._first(posixpath.join(root, relative))
            if not found:
                continue
            # Absolute imports do not search inside a package folder, and
            # standard-library names normally win over project files.
            inside_package = bool(root) and posixpath.join(root, "__init__.py") in self.paths
            package = posixpath.join(root, parts[0], "__init__.py") in self.paths
            standard = parts[0] in sys.stdlib_module_names
            if standard and inside_package:
                continue  # `import json` here means the standard library
            if not inside_package and not standard and (index < 2 or package):
                return Target("file", found, basis=f"import '{dotted}' matches {found}")
            return Target("file", found, status=Status.INFERRED, confidence="medium",
                          basis=f"'{dotted}' matches {found} only under assumptions "
                                "about the import path")
        if len(parts) > 1:
            matches = sorted({
                m for suffix in (f"{relative}.py", f"{relative}/__init__.py")
                for m in self.by_suffix.get(suffix, [])})
            if len(matches) == 1:
                return Target("file", matches[0], status=Status.INFERRED, confidence="medium",
                              basis=f"only one file ends with the path of '{dotted}'")
            if matches:
                return unresolved(dotted, "several files could be this module",
                                  tuple(matches[:10]))
        return external(dotted)

    def _script_file(self, stem: str) -> str | None:
        if stem in self.paths:
            return stem
        bare, suffix = posixpath.splitext(stem)
        # TypeScript projects often import "./x.js" for the file "x.ts".
        stems = [stem] + ([bare] if suffix in (".js", ".jsx", ".mjs") else [])
        for candidate in stems:
            for option in (*(candidate + s for s in _JS_SUFFIXES),
                           *(posixpath.join(candidate, "index" + s) for s in _JS_SUFFIXES)):
                if option in self.paths:
                    return option
        return None

    def script_module(self, path: str, module: str) -> Target:
        if module.startswith("."):
            joined = posixpath.normpath(posixpath.join(posixpath.dirname(path), module))
            if joined == ".." or joined.startswith("../"):
                return unresolved(module, "relative import goes above the project")
            found = self._script_file("" if joined == "." else joined) or (
                self._script_file("index") if joined == "." else None)
            if found:
                return Target("file", found, basis=f"relative import '{module}'")
            return unresolved(module, "relative import has no matching file")
        if module.startswith(("@/", "~/")):
            parts = path.split("/")
            for depth in range(len(parts) - 1, -1, -1):
                found = self._script_file(posixpath.join(*parts[:depth], "src", module[2:]))
                if found:
                    return Target("file", found, status=Status.INFERRED, confidence="medium",
                                  basis=f"alias '{module}' assumed to mean a 'src' folder")
            return unresolved(module, "path alias could not be matched")
        return external(module)

    def _java_module(self, ref: ImportRef, name: str) -> Target:
        full = f"{ref.module}.{name}"
        if name == "*":
            return external(full, "wildcard import")
        suffix = full.replace(".", "/") + ".java"
        matches = self.by_suffix.get(suffix, [])
        if len(matches) == 1:
            return Target("file", matches[0], basis=f"import '{full}' matches the file path")
        if matches:
            return unresolved(full, "several files declare this class", tuple(matches[:10]))
        return external(full)

    # ---- names -----------------------------------------------------------------

    def symbol(self, path: str, members: list[str], hops: int = 0) -> Target:
        """Find ``members`` (e.g. ["Service", "run"]) inside a file."""
        pending = unresolved(".".join(members), f"not found in {path}")
        found = self._cached(("symbol", path, tuple(members)),
                             lambda: self._symbol(path, members, hops), pending)
        assert found is not None
        return found

    def _symbol(self, path: str, members: list[str], hops: int) -> Target:
        if not members:
            return Target("file", path, basis="the module itself")
        result = self.files.get(path)
        if result is None:
            return unresolved(".".join(members), f"{path} was not analysed")
        head, rest = members[0], members[1:]
        alias = self.exports[path].get(head)
        if alias and alias.local:
            head = alias.local
        # A script module only offers what it exports.
        hidden = result.language in _SCRIPTS and alias is None
        found = None if hidden else self.symbols[path].get(".".join([head, *rest]))
        if found:
            return Target("symbol", path, found, basis=f"defined in {path}")
        missing = unresolved(".".join(members), f"not found in {path}")
        if hops >= _MAX_HOPS:
            return missing
        # An object created in that module, e.g. "service = Service()".
        described = None if hidden else result.instances.get(head)
        if described and len(rest) == 1:
            return self.method_of(path, described.removeprefix("local:"), rest[0], hops + 1)
        # Re-exported names.
        for ref, name in self.imports[path].get(head, []):
            target, extra = self.module(path, ref, name)
            if target.kind == "file":
                inner = self.symbol(target.path, [*extra, *rest], hops + 1)
                return weaken(inner, target.status, target.confidence, f"re-exported by {path}")
        for ref in self.reexports[path]:
            names = {(item.alias or item.name): item.name for item in ref.names}
            if head not in names and "*" not in names:
                continue
            target = self.script_module(path, ref.module)
            if target.kind != "file":
                continue
            inner = self.symbol(target.path, [names.get(head, head), *rest], hops + 1)
            if inner.kind == "symbol":
                return weaken(inner, target.status, target.confidence, f"re-exported by {path}")
        return missing

    def through_import(self, path: str, dotted: str) -> Target:
        """Resolve a name whose first part was imported by this file."""
        pending = unresolved(dotted, "the import could not be followed")
        found = self._cached(("import", path, dotted),
                             lambda: self._through_import(path, dotted), pending)
        assert found is not None
        return found

    def _through_import(self, path: str, dotted: str) -> Target:
        parts = dotted.split(".")
        entries = self.imports.get(path, {}).get(parts[0])
        if not entries:
            return unresolved(dotted, "the import could not be identified")
        if parts[0] in self.ambiguous[path]:
            return unresolved(dotted, f"'{parts[0]}' is imported from several places")
        result = self.files[path]
        ref, name = entries[0]
        rest = parts[1:]
        if result.language == "Python" and name == "*" and ref.names[0].alias is None:
            # "import a.b": choose the longest imported module that the call starts with.
            modules = {r.module: r for r, _ in entries}
            prefixes = (".".join(parts[:size]) for size in range(len(parts), 0, -1))
            match = next((p for p in prefixes if p in modules), None)
            if match is None:
                return unresolved(dotted, "no imported module matches this name")
            ref = modules[match]
            rest = parts[len(ref.module.split(".")):]
        target, members = self.module(path, ref, name)
        if target.kind == "external":
            full = [target.name, *(m for m in [*members, *rest] if m != "default")]
            return external(".".join(full))
        if target.kind != "file":
            return target
        members = [*members, *rest]
        if result.language == "Java":
            members = [posixpath.basename(target.path).removesuffix(".java"), *rest]
        elif result.language != "Python" and name == "*" and not members:
            members = ["default"]  # calling a required module directly
        inner = self.symbol(target.path, members)
        return weaken(inner, target.status, target.confidence, target.basis)

    def type_named(self, path: str, name: str) -> Target:
        """Find the class or interface that ``name`` refers to in this file."""
        result = self.files[path]
        parts = name.split(".")
        local = self.symbols[path].get(name)
        if local is None and result.language == "Java":
            local = self.classes[path].get(name)
        if local is not None and local.kind in CLASS_KINDS:
            return Target("symbol", path, local, basis="defined in the same file")
        if parts[0] in self.imports.get(path, {}):
            found = self.through_import(path, name)
        elif result.language == "Java":
            found = self._java_neighbour(path, parts[0])
        else:
            return external(name, "name is not defined or imported in the project")
        if found.kind == "symbol" and found.symbol and found.symbol.kind not in CLASS_KINDS:
            return unresolved(name, "the name does not refer to a class")
        return found

    def _java_neighbour(self, path: str, name: str) -> Target:
        sibling = posixpath.join(posixpath.dirname(path), f"{name}.java")
        if sibling in self.files:
            return self.symbol(sibling, [name])
        matches = self.by_suffix.get(f"{name}.java", [])
        if len(matches) == 1:
            return weaken(self.symbol(matches[0], [name]), Status.INFERRED, "medium",
                          f"only one file is named {name}.java")
        if matches:
            return unresolved(name, "several classes have this name", tuple(matches[:10]))
        return external(name, "not found in the project")

    def method_of(
        self, path: str, type_name: str, method: str, hops: int = 0
    ) -> Target:
        """``method`` on an object of type ``type_name``. Always an inference."""
        owner = self.type_named(path, type_name)
        if owner.kind == "external":
            return owner
        if owner.kind != "symbol" or owner.symbol is None:
            # e.g. an object returned by a function: its type cannot be known.
            return self.known(f"{type_name}.{method}", "the object's type was not found")
        found = self.in_class(owner.path, owner.symbol, method, hops)
        if found is not None:
            return weaken(found, Status.INFERRED, "high",
                          f"method on an object declared or created as '{type_name}'")
        if self.files[path].language == "Java":
            return weaken(owner, Status.INFERRED, "medium",
                          f"'{method}' is inherited or generated for '{type_name}'")
        return unresolved(f"{type_name}.{method}", "the class does not define this method")

    def in_class(self, path: str, owner: Symbol, method: str, hops: int = 0) -> Target | None:
        """Look for a method in a class, then in its base classes."""
        return self._cached(
            ("method", path, owner.qualified_name, method),
            lambda: self._in_class(path, owner, method, hops), None)

    def _in_class(self, path: str, owner: Symbol, method: str, hops: int) -> Target | None:
        found = self.symbols[path].get(f"{owner.qualified_name}.{method}")
        if found:
            return Target("symbol", path, found, basis=f"method of class {owner.name}")
        if hops >= _MAX_HOPS:
            return None
        for base in owner.bases[:5]:
            parent = self.type_named(path, base)
            if parent.kind == "symbol" and parent.symbol and parent.symbol != owner:
                inherited = self.in_class(parent.path, parent.symbol, method, hops + 1)
                if inherited:
                    return weaken(inherited, Status.INFERRED, "medium",
                                  f"inherited through {base}")
        return None

    def _enclosing_class(self, path: str, caller: str | None) -> Symbol | None:
        parts = (caller or "").split(".")
        while parts:
            symbol = self.symbols[path].get(".".join(parts))
            if symbol and symbol.kind in CLASS_KINDS:
                return symbol
            parts.pop()
        return None

    def lexical(self, path: str, caller: str | None, name: str) -> Target:
        """A bare name: search from the caller's scope outwards."""
        python = self.files[path].language == "Python"
        parts = caller.split(".") if caller else []
        while True:
            scope = ".".join(parts)
            holder = self.symbols[path].get(scope) if scope else None
            # A bare name cannot see the methods of a surrounding class.
            hidden = holder is not None and holder.kind in CLASS_KINDS and (
                not python or scope != caller)
            found = None if hidden else self.symbols[path].get(
                f"{scope}.{name}" if scope else name)
            if found:
                if (path, found.qualified_name) in self.duplicates:
                    return unresolved(name, "several definitions share this name")
                return Target("symbol", path, found, basis="defined in the same file")
            if not parts:
                return unresolved(name, "definition not found")
            parts.pop()

    def known(self, name: str, basis: str) -> Target:
        """Report an unresolved target only if it could be project code."""
        places = self.callables.get(name.rpartition(".")[2])
        return unresolved(name, basis, tuple(places)) if places else IGNORED

    def resolve(
        self, path: str, caller: str | None, name: str,
        binding: str | None, receiver_type: str | None = None,
    ) -> Target:
        """What does the call, or reference, ``name`` point to?"""
        if self.files[path].language == "Java":
            return self._resolve_java(path, caller, name, receiver_type)
        parts = name.split(".")
        method = parts[-1]
        if "?" in name or "()" in name:
            if receiver_type:
                return self.method_of(path, receiver_type, method)
            return self.known(name, "called on the result of another expression")
        if binding == "self":
            if len(parts) == 2:
                owner = self._enclosing_class(path, caller)
                found = self.in_class(path, owner, method) if owner else None
                return found or self.known(name, "method not found on the enclosing class")
            if receiver_type:
                return self.method_of(path, receiver_type, method)
            return self.known(name, "the type of this attribute is not known")
        if receiver_type and len(parts) > 1:
            return self.method_of(path, receiver_type, method)
        if binding == "definition":
            if len(parts) == 1:
                return self.lexical(path, caller, name)
            head = self.lexical(path, caller, parts[0])
            if head.symbol and head.symbol.kind in CLASS_KINDS:
                found = self.in_class(path, head.symbol, method) if len(parts) == 2 else None
                if found:
                    return found
            return self.known(name, "member of a local definition was not found")
        if binding == "import":
            return self.through_import(path, name)
        if binding is None:
            return self._wildcard(path, name)
        if binding == "literal":
            return IGNORED
        return self.known(name, "refers to a variable or parameter of unknown type")

    def _wildcard(self, path: str, name: str) -> Target:
        """Undeclared names may come from "from module import *"."""
        result = self.files[path]
        if result.language != "Python" or "." in name:
            return IGNORED
        found = self._cached(
            ("wildcard", path, name), lambda: self._search_wildcard(result, name), IGNORED)
        assert found is not None
        return found

    def _search_wildcard(self, result: FileAnalysis, name: str) -> Target:
        path = result.path
        for ref in result.imports:
            if ref.names and ref.names[0].name == "*" and ref.names[0].alias is None:
                module = self.python_file(
                    path, ref.level, [p for p in ref.module.split(".") if p])
                if module.kind == "file" and name in self.symbols.get(module.path, {}):
                    return weaken(self.symbol(module.path, [name]), Status.INFERRED,
                                  "medium", f"'*' import from {module.path}")
        return IGNORED

    def _resolve_java(
        self, path: str, caller: str | None, name: str, receiver_type: str | None
    ) -> Target:
        receiver, _, method = name.rpartition(".")
        if receiver in ("", "this", "super"):
            owner = self._enclosing_class(path, caller)
            if owner is None:
                return IGNORED
            if receiver == "super":
                for base in owner.bases:
                    return self.method_of(path, base, method)
            found = self.in_class(path, owner, method)
            return found or self.known(name, "method not found in the class or its bases")
        if "?" in receiver:
            return self.known(name, "called on the result of another expression")
        if receiver_type:
            return self.method_of(path, receiver_type, method)
        head = receiver.split(".")[0]
        if head[:1].isupper() and "." not in receiver:  # static call: Type.method()
            owner = self.type_named(path, receiver)
            if owner.kind == "symbol" and owner.symbol:
                found = self.in_class(owner.path, owner.symbol, method)
                if found:
                    return weaken(found, owner.status, owner.confidence)
                return self.known(name, "static method was not found")
            return owner
        return self.known(name, "the receiver's type is not known")
