"""Java analysis with Tree-sitter, including common Spring annotations."""

import tree_sitter_java
from tree_sitter import Language, Node

from app.analysis import signal_analyzer
from app.analysis.api_analyzer import join_paths
from app.analysis.collector import MAX_ITEMS, add, clip, finish
from app.analysis.import_analyzer import Bindings, Scope, Value, instance_table
from app.analysis.models import (
    ApiRequest, ApiRoute, CallRef, ExportRef, FileAnalysis, ImportedName,
    ImportRef, Signal, Symbol,
)
from app.analysis.treesitter_utils import (
    child_of_type, end_line, line, parse, raw, record_errors, text,
)

JAVA = Language(tree_sitter_java.language())

_TYPES = {
    "class_declaration": "class", "record_declaration": "class",
    "interface_declaration": "interface", "enum_declaration": "enum",
    "annotation_type_declaration": "interface",
}
_MAPPINGS = {
    "GetMapping": "GET", "PostMapping": "POST", "PutMapping": "PUT",
    "DeleteMapping": "DELETE", "PatchMapping": "PATCH", "RequestMapping": None,
}
_REPOSITORIES = frozenset(
    {"JpaRepository", "CrudRepository", "PagingAndSortingRepository",
     "MongoRepository", "ReactiveCrudRepository", "ListCrudRepository"}
)
_REST_TEMPLATE = {
    "getForObject": "GET", "getForEntity": "GET", "postForObject": "POST",
    "postForEntity": "POST", "put": "PUT", "delete": "DELETE",
    "patchForObject": "PATCH", "exchange": "UNKNOWN",
}


def type_name(node: Node | None) -> str:
    """``List<User>`` -> ``List``; ``a.b.C`` stays as written."""
    return text(node).split("<")[0].strip()


def string_value(node: Node | None) -> tuple[str | None, bool]:
    if node is None:
        return None, True
    if node.type == "string_literal":
        return raw(node)[1:-1], False
    if node.type == "binary_expression":
        left = node.child_by_field_name("left")
        if left is not None and left.type == "string_literal":
            return raw(left)[1:-1] + "{…}", True
    return None, True


def annotations(node: Node) -> list[tuple[str, Node]]:
    modifiers = child_of_type(node, "modifiers")
    if modifiers is None:
        return []
    return [
        (text(a.child_by_field_name("name")).split(".")[-1], a)
        for a in modifiers.named_children
        if a.type in ("annotation", "marker_annotation")
    ]


def annotation_values(annotation: Node, *keys: str) -> list[Node]:
    """Values given for ``keys`` (an unnamed value counts as ``value``)."""
    holder = annotation.child_by_field_name("arguments")
    found: list[Node] = []
    for item in holder.named_children if holder is not None else []:
        if item.type == "element_value_pair":
            if text(item.child_by_field_name("key")) not in keys:
                continue
            item = item.child_by_field_name("value")
        elif "value" not in keys:
            continue
        if item is None:
            continue
        if item.type == "element_value_array_initializer":
            found += item.named_children
        else:
            found.append(item)
    return found


def mapping_paths(annotation: Node) -> list[str]:
    """Literal paths; an empty list means a path exists but is not a literal."""
    values = annotation_values(annotation, "value", "path")
    if not values:
        return [""]
    return [v for v, dynamic in map(string_value, values) if v is not None and not dynamic]


class _JavaFile:
    def __init__(self, path: str) -> None:
        self.result = FileAnalysis(path=path, language="Java")
        self.bindings = Bindings()
        self.class_prefixes: dict[str, list[str]] = {}
        self.feign: set[str] = set()  # interfaces describing outbound calls
        self.scopes: dict[int, Scope] = {}  # node id -> variables declared there

    def collect_context(self, root: Node) -> None:
        stack: list[tuple[Node, Scope]] = [(root, self.bindings.root)]
        while stack:
            node, scope = stack.pop()
            if node.type == "import_declaration":
                self._import(node)
            elif node.type in _TYPES:
                scope = self.scopes[node.id] = Scope(scope, "class")
            elif node.type in ("method_declaration", "constructor_declaration",
                               "block", "lambda_expression"):
                scope = self.scopes[node.id] = Scope(scope, "function")
            elif node.type in ("field_declaration", "local_variable_declaration",
                               "formal_parameter"):
                self._declare(node, scope)
            for child in reversed(node.named_children):
                stack.append((child, scope))

    def _declare(self, node: Node, scope: Scope) -> None:
        declared = type_name(node.child_by_field_name("type"))
        declarators = node.children_by_field_name("declarator") or [node]
        for declarator in declarators:
            name = declarator.child_by_field_name("name")
            if name is None:
                continue
            kind = declared
            if kind == "var":
                value = declarator.child_by_field_name("value")
                created = value is not None and value.type == "object_creation_expression"
                kind = type_name(value.child_by_field_name("type")) if created else ""
            scope.declare(text(name), Value("instance", kind))

    def _variable_type(self, receiver: str, scope: Scope) -> str:
        if receiver.startswith("this."):
            owner = scope.nearest("class")
            name = receiver[5:]
            return owner.value(name).qualified if owner and name in owner.sources else ""
        owner = scope
        # Unlike Python, Java methods can see the fields of enclosing classes.
        # The module scope holds imports, not variables, so the search stops there.
        while owner is not None and owner.kind != "module":
            if receiver in owner.sources:
                return owner.value(receiver).qualified
            owner = owner.parent
        return ""

    def _import(self, node: Node) -> None:
        target = child_of_type(node, "scoped_identifier", "identifier")
        if target is None:
            return
        full = text(target)
        if child_of_type(node, "asterisk") is not None:
            module, name = full, "*"
        else:
            module, _, name = full.rpartition(".")
            self.bindings.root.declare(name, Value("import", full))
        self.bindings.add_module(full)
        add(self.result, "imports", ImportRef(
            module=module, names=[ImportedName(name=name)], line=line(node)))

    def walk(self, root: Node) -> None:
        stack: list[tuple[Node, str | None, Scope]] = [(root, None, self.bindings.root)]
        while stack:
            node, scope, names = stack.pop()
            names = self.scopes.get(node.id, names)
            inner = scope
            if node.type in _TYPES:
                inner = self._type(node, scope)
            elif node.type in ("method_declaration", "constructor_declaration"):
                inner = self._method(node, scope)
            elif node.type == "method_invocation":
                self._invocation(node, scope, names)
            elif node.type == "object_creation_expression":
                created = type_name(node.child_by_field_name("type"))
                add(self.result, "calls", CallRef(
                    callee=created, line=line(node), caller=scope, kind="new"))
            for child in reversed(node.named_children):
                stack.append((child, inner, names))

    def _type(self, node: Node, scope: str | None) -> str:
        name = text(node.child_by_field_name("name"))
        qualified = clip(f"{scope}.{name}" if scope else name)
        bases: list[str] = []
        implements: list[str] = []
        superclass = node.child_by_field_name("superclass")
        if superclass is not None and superclass.named_children:
            bases.append(type_name(superclass.named_children[0]))
        for holder, bucket in (
            (node.child_by_field_name("interfaces"), implements),
            (child_of_type(node, "extends_interfaces"), bases),
        ):
            listed = child_of_type(holder, "type_list") if holder is not None else None
            bucket += [type_name(c) for c in (listed.named_children if listed else [])]
        found = annotations(node)
        kind = _TYPES[node.type]
        add(self.result, "symbols", Symbol(
            kind=kind, name=name, qualified_name=qualified, line=line(node),
            end_line=end_line(node), bases=bases, implements=implements,
            decorators=[n for n, _ in found]))
        modifiers = child_of_type(node, "modifiers")
        if scope is None and modifiers is not None and any(
            c.type == "public" for c in modifiers.children
        ):
            add(self.result, "exports", ExportRef(name=name, line=line(node)))
        for annotation_name, annotation in found:
            if annotation_name == "FeignClient":
                self.feign.add(qualified)
            if annotation_name == "RequestMapping":
                self.class_prefixes[qualified] = mapping_paths(annotation)
        if kind == "interface" and self.bindings.imports("org.springframework.data"):
            for base in bases:
                if base in _REPOSITORIES:
                    add(self.result, "signals", Signal(
                        kind="database", target=base, line=line(node), caller=qualified,
                        confidence="high", basis="interface extends a Spring Data repository"))
        return qualified

    def _method(self, node: Node, scope: str | None) -> str:
        name = text(node.child_by_field_name("name"))
        qualified = clip(f"{scope}.{name}" if scope else name)
        found = annotations(node)
        add(self.result, "symbols", Symbol(
            kind="method", name=name, qualified_name=qualified, line=line(node),
            end_line=end_line(node), decorators=[n for n, _ in found]))
        if self.bindings.imports("org.springframework"):
            for annotation_name, annotation in found:
                if annotation_name in _MAPPINGS:
                    self._route(annotation_name, annotation, qualified, scope)
        return qualified

    def _route(
        self, name: str, annotation: Node, handler: str, owner: str | None
    ) -> None:
        method = _MAPPINGS[name]
        if method is None:
            listed = [text(v).split(".")[-1]
                      for v in annotation_values(annotation, "method")]
            methods = listed or ["ANY"]
        else:
            methods = [method]
        prefixes = self.class_prefixes.get(owner or "", [""])[:20]
        found = ((prefix, path, verb) for prefix in prefixes
                 for path in mapping_paths(annotation)[:20] for verb in methods[:10])
        for prefix, path, verb in found:
            if len(self.result.routes) >= MAX_ITEMS or len(self.result.requests) >= MAX_ITEMS:
                self.result.truncated = True
                return
            url = clip(join_paths(prefix, path))
            if owner in self.feign:
                add(self.result, "requests", ApiRequest(
                    method=verb, url=url, dynamic=False, line=line(annotation),
                    caller=handler, client="FeignClient", confidence="high",
                    basis=f"@{name} on a @FeignClient interface"))
                continue
            add(self.result, "routes", ApiRoute(
                method=verb, path=url, line=line(annotation), handler=handler,
                router=owner, framework="Spring", confidence="high",
                basis=f"@{name} annotation with Spring imports"))

    def _invocation(self, node: Node, scope: str | None, names: Scope) -> None:
        name = text(node.child_by_field_name("name"))
        target = node.child_by_field_name("object")
        if target is None:
            receiver = ""
        elif target.type in ("identifier", "field_access", "this", "super"):
            receiver = text(target)
        else:
            receiver = "?"
        callee = clip(f"{receiver}.{name}" if receiver else name)
        at = line(node.child_by_field_name("name") or node)
        declared = self._variable_type(receiver, names) if receiver else ""
        add(self.result, "calls", CallRef(
            callee=callee, line=at, caller=scope,
            binding="instance" if declared else None, receiver_type=declared or None))
        shadowed = bool(self._variable_type(receiver.split(".")[0], names))
        match = signal_analyzer.match_call(
            None if shadowed else self.bindings.resolve(callee, self.bindings.root))
        if match:
            kind, found, confidence, basis = match
            add(self.result, "signals", Signal(
                kind=kind, target=found, line=at, caller=scope,
                confidence=confidence, basis=clip(basis)))
        if (
            name in _REST_TEMPLATE
            and self._variable_type(receiver, names) == "RestTemplate"
            and self.bindings.imports("org.springframework")
        ):
            holder = node.child_by_field_name("arguments")
            args = holder.named_children if holder is not None else []
            if not args:
                return
            url, dynamic = string_value(args[0])
            add(self.result, "requests", ApiRequest(
                method=_REST_TEMPLATE[name], url=url,
                dynamic=dynamic, line=at, caller=scope, client="RestTemplate",
                confidence="high", basis=f"'{receiver}' is declared as RestTemplate"))


def analyze_java(path: str, source: str) -> FileAnalysis:
    analyzer = _JavaFile(path)
    root = parse(source, JAVA)
    record_errors(root, analyzer.result)
    analyzer.collect_context(root)
    analyzer.walk(root)
    analyzer.result.instances = instance_table(list(analyzer.scopes.values()))
    return finish(analyzer.result)
