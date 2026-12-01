"""JavaScript and JSX analysis with Tree-sitter."""

from itertools import islice

import tree_sitter_javascript
from tree_sitter import Language, Node

from app.analysis import signal_analyzer
from app.analysis.api_analyzer import HTTP_METHODS, join_paths, looks_like_url
from app.analysis.collector import add, clip, finish
from app.analysis.import_analyzer import (
    DEFINITION, LITERAL, UNKNOWN, Bindings, Scope, Value, instance_table,
)
from app.analysis.models import (
    ApiRequest, ApiRoute, CallRef, ExportRef, FileAnalysis, ImportedName,
    ImportRef, RouterMount, Signal, Symbol, UiEvent,
)
from app.analysis.treesitter_utils import (
    child_of_type, descendants, end_line, line, parse, raw, record_errors, text,
)

JAVASCRIPT = Language(tree_sitter_javascript.language())

_FUNCTION_VALUES = frozenset(
    {"arrow_function", "function_expression", "function", "generator_function"}
)
_CLASS_NODES = frozenset({"class_declaration", "abstract_class_declaration", "class"})
_TYPE_NODES = {
    "interface_declaration": "interface", "enum_declaration": "enum",
    "type_alias_declaration": "type",
}
_ROUTE_VERBS = HTTP_METHODS | {"all"}
_SERVER_FACTORIES = {
    "express": "Express", "express.Router": "Express", "fastify": "Fastify",
    "koa-router": "Koa", "@koa/router": "Koa",
}
_NEST_VERBS = {"Get": "GET", "Post": "POST", "Put": "PUT", "Delete": "DELETE",
               "Patch": "PATCH", "Head": "HEAD", "Options": "OPTIONS", "All": "ANY"}
_CLIENT_NAMES = ("api", "client", "http", "request")
_ROUTER_NAMES = ("app", "router", "server", "api")
_FUNCTION_NODES = _FUNCTION_VALUES | {
    "function_declaration", "generator_function_declaration", "method_definition",
}
_BLOCK_NODES = frozenset(
    {"statement_block", "for_statement", "for_in_statement", "catch_clause"}
)
_BUILTIN_TYPES = frozenset(
    {"Map", "Set", "WeakMap", "Array", "Object", "URLSearchParams", "FormData", "Headers"}
)
_LITERAL_NODES = frozenset({"object", "array", "string", "template_string", "number"})
_MAX_JSX_NODES = 300


def callee_name(node: Node | None) -> str:
    """Render ``a.b().c`` as text; unknown expressions become ``?``."""
    parts: list[str] = []
    while node is not None and len(parts) <= 30:
        if node.type == "member_expression":
            parts.append("." + text(node.child_by_field_name("property")))
            node = node.child_by_field_name("object")
        elif node.type == "call_expression":
            parts.append("()")
            node = node.child_by_field_name("function")
        elif node.type in ("non_null_expression", "parenthesized_expression", "await_expression"):
            node = node.named_children[0] if node.named_children else None
        elif node.type in ("identifier", "this", "super", "import", "type_identifier"):
            parts.append(text(node))
            return clip("".join(reversed(parts)))
        else:
            break
    parts.append("?")
    return clip("".join(reversed(parts)))


def string_value(node: Node | None) -> tuple[str | None, bool]:
    """Return (text, is_dynamic). Runtime parts appear as ``{name}``."""
    if node is None:
        return None, True
    if node.type == "string":
        return "".join(raw(child) for child in node.named_children), False
    if node.type == "template_string":
        pieces, dynamic = [], False
        for child in node.named_children:
            if child.type == "template_substitution":
                dynamic = True
                inner = child.named_children[0] if child.named_children else None
                name = callee_name(inner)
                pieces.append("{" + ("…" if "?" in name else name) + "}")
            else:
                pieces.append(raw(child))
        return "".join(pieces), dynamic
    if node.type == "binary_expression":
        left = node.child_by_field_name("left")
        if left is not None and left.type == "string":
            return (string_value(left)[0] or "") + "{…}", True
    return None, True


def arguments(call: Node) -> list[Node]:
    holder = call.child_by_field_name("arguments")
    if holder is None or holder.type != "arguments":
        return []
    return [child for child in holder.named_children if child.type != "comment"]


def object_property(node: Node | None, key: str) -> Node | None:
    """The value of ``key`` in an object literal such as ``{ method: "POST" }``."""
    if node is None or node.type != "object":
        return None
    for child in node.named_children:
        if child.type == "pair":
            if text(child.child_by_field_name("key")).strip("\"'") == key:
                return child.child_by_field_name("value")
        elif child.type == "shorthand_property_identifier" and text(child) == key:
            return child
    return None


def pattern_names(node: Node | None) -> list[str]:
    """Every variable a parameter or destructuring pattern introduces."""
    names: list[str] = []
    stack = [node] if node is not None else []
    while stack and len(names) < 100:
        current = stack.pop()
        if current.type in ("identifier", "shorthand_property_identifier_pattern"):
            names.append(text(current))
        elif current.type in ("required_parameter", "optional_parameter"):
            stack.append(current.child_by_field_name("pattern"))
        elif current.type in ("assignment_pattern", "object_assignment_pattern"):
            stack.append(current.child_by_field_name("left"))
        elif current.type == "pair_pattern":
            stack.append(current.child_by_field_name("value"))
        elif current.type in ("object_pattern", "array_pattern", "rest_pattern",
                              "formal_parameters"):
            stack.extend(reversed(current.named_children))
        stack = [item for item in stack if item is not None]
    return names


class JavaScriptFile:
    def __init__(self, path: str, language: str = "JavaScript") -> None:
        self.result = FileAnalysis(path=path, language=language)
        self.bindings = Bindings()
        self.scopes: dict[int, Scope] = {}  # node id -> scope it creates
        self.local_names: set[str] = set()  # functions defined in this file
        # Method and class node id -> its decorators, gathered while walking.
        self.attached: dict[int, list[Node]] = {}
        self._controllers: dict[int, Node | bool | None] = {}

    # ---- first pass: what every name means, scope by scope ----------------

    def collect_context(self, root: Node) -> None:
        assignments: list[tuple[Node, Scope]] = []
        # (node, scope, parent, grandparent). Node.parent is avoided: it is slow.
        stack: list[tuple[Node, Scope, Node | None, Node | None]] = [
            (root, self.bindings.root, None, None)]
        while stack:
            node, scope, parent, grandparent = stack.pop()
            kind = node.type
            inner = scope
            if kind in ("function_declaration", "generator_function_declaration"):
                name = text(node.child_by_field_name("name"))
                scope.declare(name, DEFINITION)
                self.local_names.add(name)
            elif kind in _CLASS_NODES:
                name_node = node.child_by_field_name("name")
                if name_node is not None:
                    scope.declare(text(name_node), DEFINITION)
                inner = self.scopes[node.id] = Scope(scope, "class")
            if kind in _FUNCTION_NODES:
                inner = self.scopes[node.id] = Scope(scope, "function")
                parameters = (node.child_by_field_name("parameters")
                              or node.child_by_field_name("parameter"))
                for name in pattern_names(parameters):
                    inner.declare(name, UNKNOWN)
            elif kind in _BLOCK_NODES:
                inner = self.scopes[node.id] = Scope(scope, "block")
                target = node.child_by_field_name(
                    "parameter" if kind == "catch_clause" else "left")
                if kind != "for_statement":
                    for name in pattern_names(target):
                        inner.declare(name, UNKNOWN)
            elif kind == "import_statement":
                self._import(node)
            elif kind == "export_statement":
                source = node.child_by_field_name("source")
                if source is not None:
                    self._re_export_import(node, source)
            elif kind == "call_expression":
                self._require(node, scope, parent, grandparent)
            elif kind == "variable_declarator":
                self._declarator(node, scope, parent)
            elif kind == "assignment_expression":
                assignments.append((node, scope))
            self._attach_decorators(node)
            for child in reversed(node.named_children):
                stack.append((child, inner, node, parent))
        # Applied last, when every declaration is known.
        for node, scope in assignments:
            self._assignment(node, scope)

    def _attach_decorators(self, node: Node) -> None:
        if node.type == "class_body":
            pending: list[Node] = []
            for child in node.named_children:
                if child.type == "decorator":
                    pending.append(child)
                elif child.type != "comment":
                    if pending:
                        self.attached[child.id] = pending
                    pending = []
        elif node.type == "export_statement":
            outer = [c for c in node.named_children if c.type == "decorator"]
            declaration = node.child_by_field_name("declaration")
            if outer and declaration is not None:
                self.attached[declaration.id] = outer

    def _add_import(self, module: str, names: list[ImportedName], node: Node) -> None:
        self.bindings.add_module(module)
        add(self.result, "imports", ImportRef(
            module=module, names=names, line=line(node),
            reexport=node.type == "export_statement"))

    def _import(self, node: Node) -> None:
        source = node.child_by_field_name("source")
        required = child_of_type(node, "import_require_clause")
        if required is not None:  # TypeScript: import x = require("y")
            module = string_value(required.child_by_field_name("source"))[0]
            local = text(child_of_type(required, "identifier"))
            if module:
                self.bindings.root.declare(local, Value("import", module))
                self._add_import(module, [ImportedName(name="*", alias=local)], node)
            return
        module = string_value(source)[0]
        if module is None:
            return
        names: list[ImportedName] = []
        clause = child_of_type(node, "import_clause")
        for part in clause.named_children if clause is not None else []:
            if part.type == "identifier":
                names.append(ImportedName(name="default", alias=text(part)))
                self.bindings.root.declare(text(part), Value("import", module))
            elif part.type == "namespace_import":
                local = text(child_of_type(part, "identifier"))
                names.append(ImportedName(name="*", alias=local))
                self.bindings.root.declare(local, Value("import", module))
            elif part.type == "named_imports":
                for item in part.named_children:
                    if item.type != "import_specifier":
                        continue
                    name = text(item.child_by_field_name("name"))
                    alias = text(item.child_by_field_name("alias")) or None
                    names.append(ImportedName(name=name, alias=alias))
                    qualified = module if name == "default" else f"{module}.{name}"
                    self.bindings.root.declare(alias or name, Value("import", qualified))
        self._add_import(module, names, node)

    def _re_export_import(self, node: Node, source: Node) -> None:
        module = string_value(source)[0]
        if module is None:
            return
        clause = child_of_type(node, "export_clause")
        names = [
            ImportedName(name=text(s.child_by_field_name("name")),
                         alias=text(s.child_by_field_name("alias")) or None)
            for s in (clause.named_children if clause is not None else [])
            if s.type == "export_specifier"
        ] or [ImportedName(name="*")]
        self._add_import(module, names, node)

    def _require(
        self, node: Node, scope: Scope, parent: Node | None, grandparent: Node | None
    ) -> None:
        function = node.child_by_field_name("function")
        if function is None or raw(function) not in ("require", "import"):
            return
        args = arguments(node)
        module = string_value(args[0])[0] if args else None
        if module is None:
            return
        if parent is not None and parent.type == "await_expression":
            parent = grandparent
            grandparent = None
        names = [ImportedName(name="*")]
        if parent is not None and parent.type == "variable_declarator":
            target = parent.child_by_field_name("name")
            if target is not None and target.type == "identifier":
                scope.declare(text(target), Value("import", module))
                names = [ImportedName(name="*", alias=text(target))]
            elif target is not None and target.type == "object_pattern":
                names = []
                for part in target.named_children[:100]:
                    if part.type == "shorthand_property_identifier_pattern":
                        key = local = text(part)
                    elif part.type == "pair_pattern":
                        key = text(part.child_by_field_name("key"))
                        local = text(part.child_by_field_name("value"))
                    else:
                        continue
                    scope.declare(local, Value("import", f"{module}.{key}"))
                    names.append(ImportedName(name=key, alias=None if key == local else local))
        elif (parent is not None and parent.type == "member_expression"
              and grandparent is not None and grandparent.type == "variable_declarator"):
            member = text(parent.child_by_field_name("property"))
            local = text(grandparent.child_by_field_name("name"))
            scope.declare(local, Value("import", f"{module}.{member}"))
            names = [ImportedName(name=member, alias=local)]
        self._add_import(module, names, node)

    def _declarator(self, node: Node, scope: Scope, parent: Node | None) -> None:
        name = node.child_by_field_name("name")
        value = node.child_by_field_name("value")
        if name is None:
            return
        # "var" belongs to the function; "const" and "let" to the block.
        if parent is not None and parent.type == "variable_declaration":
            scope = scope.nearest("function") or self.bindings.root
        if self._is_require(value):
            return  # declared by _require
        if name.type != "identifier":
            for local in pattern_names(name):
                scope.declare(local, UNKNOWN)
            return
        local = text(name)
        if value is not None and (value.type in _FUNCTION_VALUES or (
            value.type == "call_expression"
            and callee_name(value.child_by_field_name("function")).endswith("useCallback")
        )):
            self.local_names.add(local)
            scope.declare(local, DEFINITION)
            return
        scope.declare(local, self._source(value, scope))

    def _is_require(self, value: Node | None) -> bool:
        for _ in range(2):  # unwrap "await" and ".member"
            if value is not None and value.type == "await_expression":
                value = value.named_children[0] if value.named_children else None
            elif value is not None and value.type == "member_expression":
                value = value.child_by_field_name("object")
        if value is None or value.type != "call_expression":
            return False
        return raw(value.child_by_field_name("function")) in ("require", "import")

    def _source(self, value: Node | None, scope: Scope):
        """Describe an assigned value; resolved later, once imports are known."""
        if value is not None and value.type == "await_expression" and value.named_children:
            value = value.named_children[0]
        if value is None or value.type in ("null", "undefined"):
            return None
        if value.type in _LITERAL_NODES:
            return LITERAL
        if value.type == "call_expression":
            factory = value.child_by_field_name("function")
        elif value.type == "new_expression":
            factory = value.child_by_field_name("constructor")
        else:
            return UNKNOWN
        # require("fastify")()
        module = None
        if factory is not None and factory.type == "call_expression":
            inner = factory.child_by_field_name("function")
            args = arguments(factory)
            if raw(inner) == "require" and args:
                module = string_value(args[0])[0]
        callee = callee_name(factory)
        args = arguments(value)
        base = string_value(object_property(args[0] if args else None, "baseURL"))[0] or ""

        def built() -> Value:
            if module:
                return Value("instance", module, written=callee)
            qualified = self.bindings.resolve(callee, scope)
            if qualified:
                return Value("instance", qualified,
                             base if qualified == "axios.create" else "", callee)
            found = self.bindings.lookup(callee.split(".")[0], scope)
            if found and found.kind == "definition":
                return Value("instance", written=callee)
            builtin = callee in _BUILTIN_TYPES and scope.owner(callee) is None
            return LITERAL if builtin else UNKNOWN

        return built

    def _assignment(self, node: Node, scope: Scope) -> None:
        left = node.child_by_field_name("left")
        if left is None:
            return
        source = self._source(node.child_by_field_name("right"), scope)
        if left.type == "identifier":
            owner = scope.owner(text(left))
            if owner is not None and source is not None:
                owner.declare(text(left), source)
        elif left.type == "member_expression" and raw(
            left.child_by_field_name("object")
        ) == "this":
            owner = scope.nearest("class")
            if owner is not None:
                owner.declare(callee_name(left), source)

    # ---- second pass -------------------------------------------------------

    def walk(self, root: Node) -> None:
        # (node, enclosing name, name scope, parent, grandparent)
        stack: list[tuple[Node, str | None, Scope, Node | None, Node | None]] = [
            (root, None, self.bindings.root, None, None)]
        while stack:
            node, scope, names, parent, grandparent = stack.pop()
            names = self.scopes.get(node.id, names)
            inner = self._define(node, scope, parent, grandparent)
            if node.type in ("call_expression", "new_expression"):
                self._call(node, scope, names)
            elif node.type in ("jsx_opening_element", "jsx_self_closing_element"):
                self._jsx(node, scope, names)
            elif node.type == "export_statement":
                # Exports inside a namespace or "declare module" are not file exports.
                if parent is not None and parent.type == "program":
                    self._export(node)
            elif node.type == "assignment_expression":
                self._commonjs_export(node)
            for child in reversed(node.named_children):
                stack.append((child, inner, names, node, parent))

    def _add_symbol(
        self, kind: str, name: str, scope: str | None, node: Node, **extra: list[str]
    ) -> str:
        qualified = clip(f"{scope}.{name}" if scope else name)
        add(self.result, "symbols", Symbol(
            kind=kind, name=name, qualified_name=qualified,
            line=line(node), end_line=end_line(node), **extra))
        return qualified

    def _define(
        self, node: Node, scope: str | None, parent: Node | None, owner: Node | None
    ) -> str | None:
        """Record a definition and return the scope that applies inside it."""
        kind = node.type
        name_node = node.child_by_field_name("name")
        if kind in ("function_declaration", "generator_function_declaration"):
            return self._add_symbol("function", text(name_node), scope, node)
        if kind in _CLASS_NODES and name_node is not None:
            bases, implements = self.heritage(node)
            decorators = self.decorators(node)
            qualified = self._add_symbol(
                "class", text(name_node), scope, node, bases=bases,
                implements=implements, decorators=[d[0] for d in decorators])
            return qualified
        if kind in _TYPE_NODES:
            bases = []
            clause = child_of_type(node, "extends_type_clause")
            if clause is not None:
                bases = [text(c) for c in clause.named_children]
            return self._add_symbol(_TYPE_NODES[kind], text(name_node), scope, node, bases=bases)
        if kind == "method_definition":
            decorators = self.decorators(node)
            in_class = parent is not None and parent.type == "class_body"
            qualified = self._add_symbol(
                "method" if in_class else "function", text(name_node), scope, node,
                decorators=[d[0] for d in decorators])
            if in_class:
                self._nest_route(decorators, owner, qualified, scope)
            return qualified
        value = node.child_by_field_name("value")
        if kind == "variable_declarator" and value is not None:
            # const f = () => {}   and   const f = useCallback(() => {}, [])
            if value.type == "call_expression":
                args = arguments(value)
                called = callee_name(value.child_by_field_name("function"))
                if called.split(".")[-1] == "useCallback" and args:
                    value = args[0]
            if value.type in _FUNCTION_VALUES:
                return self._add_symbol("function", text(name_node), scope, node)
        if kind in ("field_definition", "public_field_definition", "pair"):
            if value is not None and value.type in _FUNCTION_VALUES:
                label = name_node or node.child_by_field_name(
                    "key" if kind == "pair" else "property")
                return self._add_symbol(
                    "function" if kind == "pair" else "method",
                    text(label).strip("\"'"), scope, node)
        return scope

    def heritage(self, node: Node) -> tuple[list[str], list[str]]:
        heritage = child_of_type(node, "class_heritage")
        if heritage is None:
            return [], []
        return [callee_name(c) for c in heritage.named_children], []

    def decorators(self, node: Node) -> list[tuple[str, Node | None]]:
        """(name, call node) for each decorator attached to a class or method."""
        found = [c for c in node.named_children if c.type == "decorator"]
        found += self.attached.get(node.id, [])
        result = []
        for decorator in found:
            expression = decorator.named_children[0] if decorator.named_children else None
            if expression is not None and expression.type == "call_expression":
                result.append(
                    (callee_name(expression.child_by_field_name("function")), expression))
            else:
                result.append((callee_name(expression), None))
        return result

    def _nest_route(
        self, decorators: list[tuple[str, Node | None]], owner: Node | None,
        handler: str, scope: str | None,
    ) -> None:
        if owner is None or not decorators or not self.bindings.imports("@nestjs/common"):
            return
        if owner.id not in self._controllers:
            self._controllers[owner.id] = next(
                (c for n, c in self.decorators(owner) if n == "Controller"), False)
        controller = self._controllers[owner.id]
        if controller is False:
            return
        for name, call in decorators:
            if name not in _NEST_VERBS or call is None:
                continue
            prefix_args = arguments(controller) if controller is not None else []
            path_args = arguments(call)
            prefix = string_value(prefix_args[0])[0] if prefix_args else ""
            path = string_value(path_args[0])[0] if path_args else ""
            add(self.result, "routes", ApiRoute(
                method=_NEST_VERBS[name], path=clip(join_paths(prefix or "", path or "")),
                line=line(call), handler=handler, router=scope, framework="NestJS",
                confidence="high", basis="NestJS controller and method decorators"))

    def _call(self, node: Node, scope: str | None, names: Scope) -> None:
        is_new = node.type == "new_expression"
        function = node.child_by_field_name("constructor" if is_new else "function")
        callee = callee_name(function)
        if callee in ("?", "require", "import"):
            return
        # In a multi-line chain, report the line holding the method name.
        member = function is not None and function.type == "member_expression"
        at = line((function.child_by_field_name("property") or node) if member else node)
        binding, receiver_type = self.bindings.describe(callee, names)
        add(self.result, "calls", CallRef(
            callee=callee, line=at, caller=scope, kind="new" if is_new else "call",
            binding=binding, receiver_type=receiver_type))
        qualified = self.bindings.resolve(callee, names)
        match = signal_analyzer.match_call(qualified)
        if match:
            kind, target, confidence, basis = match
            args = arguments(node)
            resource = None
            if kind == "model_load" and args:
                value = string_value(args[0])[0]
                resource = value or None
            add(self.result, "signals", Signal(
                kind=kind, target=clip(target), resource=resource, line=at,
                origin=qualified,
                caller=scope, confidence=confidence, basis=clip(basis)))
        if not is_new:
            if not self._server_route(node, function, scope, names):
                self._request(node, callee, qualified, scope, names, at)

    def _server_route(
        self, node: Node, function: Node | None, scope: str | None, names: Scope
    ) -> bool:
        """Record Express-style routes. Returns True if the call was one."""
        if function is None or function.type != "member_expression":
            return False
        verb = text(function.child_by_field_name("property"))
        if verb not in _ROUTE_VERBS and verb != "use":
            return False
        target = function.child_by_field_name("object")
        args = arguments(node)
        chained_path = None
        # router.route("/x").get(a).post(b): walk back to the .route() call.
        inner = target
        for _ in range(30):  # bounded, so long chains stay fast
            if inner is None or inner.type != "call_expression":
                break
            member = inner.child_by_field_name("function")
            if member is None or member.type != "member_expression":
                break
            if text(member.child_by_field_name("property")) == "route":
                inner_args = arguments(inner)
                chained_path = string_value(inner_args[0])[0] if inner_args else None
                target = member.child_by_field_name("object")
                break
            inner = member.child_by_field_name("object")
        receiver = callee_name(target)
        value = self.bindings.lookup(receiver, names)
        constructor = self.bindings.instance(receiver, names)
        framework = _SERVER_FACTORIES.get(constructor)
        if verb == "use" and framework and len(args) >= 2:
            prefix = string_value(args[0])[0]
            if prefix is not None and prefix.startswith("/") and self._is_router(args[-1], names):
                add(self.result, "router_mounts", RouterMount(
                    parent=receiver, child=self._mounted_name(args[-1]),
                    prefix=clip(prefix), line=line(node)))
                return True
        if verb not in _ROUTE_VERBS:
            return False
        if chained_path is not None:
            path, handlers = chained_path, args
        else:
            path = string_value(args[0])[0] if args else None
            handlers = args[1:]
        if path is None or not path.startswith("/") or not handlers:
            return False
        last = handlers[-1]
        library = self.bindings.imports("express", "fastify")
        # An object known to be something else is never treated as a router.
        other = constructor or (value is not None and value.kind == "literal")
        router_like = receiver.split(".")[-1].lower().endswith(_ROUTER_NAMES)
        if framework:
            confidence, basis = "high", f"'{receiver}' is created from {constructor}"
        elif other or not router_like:
            return False
        elif library and (receiver.split(".")[-1].lower().endswith(("app", "router"))):
            framework = "Fastify" if library == "fastify" else "Express"
            confidence = "medium"
            basis = "route-style call on 'app' or 'router' in a server file"
        elif receiver in ("app", "router") and last.type in _FUNCTION_VALUES:
            framework, confidence = "unknown", "low"
            basis = "name, path and callback only; the router is defined elsewhere"
        else:
            return False
        if last.type in _FUNCTION_VALUES:
            handler, handler_binding = scope, "inline"
        else:
            handler = callee_name(last)
            handler_binding = self.bindings.describe(handler, names)[0]
        add(self.result, "routes", ApiRoute(
            method="ANY" if verb == "all" else verb.upper(), path=clip(path),
            line=line(function.child_by_field_name("property") or node),
            handler=None if handler == "?" else handler, router=receiver,
            handler_binding=handler_binding,
            framework=framework, confidence=confidence, basis=clip(basis)))
        return True

    def _mounted_name(self, node: Node) -> str:
        """The router variable, or the module path of an inline ``require``."""
        if node.type == "call_expression":
            args = arguments(node)
            return (string_value(args[0])[0] or "?") if args else "?"
        return callee_name(node)

    def _is_router(self, node: Node, names: Scope) -> bool:
        """Is this ``app.use`` argument a router, rather than middleware?"""
        if node.type == "call_expression":
            if raw(node.child_by_field_name("function")) != "require":
                return False
            args = arguments(node)
            module = string_value(args[0])[0] if args else None
            return bool(module and module.startswith(".") and "route" in module.lower())
        name = callee_name(node)
        if self.bindings.instance(name, names) in _SERVER_FACTORIES:
            return True
        target = self.bindings.resolve(name, names) or ""
        return target.startswith(".") and "route" in f"{name} {target}".lower()

    def _request(
        self, node: Node, callee: str, qualified: str | None, scope: str | None,
        names: Scope, at: int,
    ) -> None:
        args = arguments(node)
        if not args:
            return
        receiver, _, verb = callee.rpartition(".")
        value = self.bindings.lookup(receiver or callee, names)
        constructor = self.bindings.instance(receiver, names)
        direct = self.bindings.instance(callee, names)
        url_node, config, base, method = args[0], None, "", "UNKNOWN"
        # The browser's fetch, unless the file gives the name another meaning.
        head = callee.split(".")[0]
        global_fetch = callee in ("fetch", "window.fetch") and (
            self.bindings.lookup(head, names) is None)
        if global_fetch or (qualified or "").startswith(("node-fetch", "cross-fetch")):
            client, confidence, basis = "fetch", "high", "call to fetch()"
            config = args[1] if len(args) > 1 else None
            method_node = object_property(config, "method")
            if method_node is not None:
                method = (string_value(method_node)[0] or "UNKNOWN").upper()
            elif config is None or (config.type == "object" and not any(
                c.type == "spread_element" for c in config.named_children)):
                method = "GET"
        elif qualified == "axios" or direct == "axios.create":
            client, confidence, basis = "axios", "high", "axios called directly"
            if args[0].type == "object":
                url_node, config = object_property(args[0], "url"), args[0]
            else:
                config = args[1] if len(args) > 1 else None
            found = self.bindings.lookup(callee, names)
            base = found.base_url if found else ""
            method = (string_value(object_property(config, "method"))[0] or "GET").upper()
        elif (qualified or "").startswith("axios.") or constructor == "axios.create":
            if verb not in HTTP_METHODS | {"request"}:
                return
            client, confidence = "axios", "high"
            basis = "axios client resolved from this file"
            base = value.base_url if value and constructor else ""
            if verb == "request":
                url_node = object_property(args[0], "url")
                method = (string_value(object_property(args[0], "method"))[0] or "GET").upper()
            else:
                method = verb.upper()
        elif verb in HTTP_METHODS and not constructor and not (
            value and value.kind == "literal"
        ):
            last = receiver.split(".")[-1].lower()
            value = string_value(args[0])[0]
            if not last.endswith(_CLIENT_NAMES) or not value or not looks_like_url(value):
                return
            angular = self.bindings.imports("@angular/common")
            client, method = receiver, verb.upper()
            confidence = "medium" if angular else "low"
            basis = ("Angular HttpClient naming" if angular else
                     "object name and URL shape only; the client is defined elsewhere")
        else:
            return
        if url_node is None:
            return
        url, dynamic = string_value(url_node)
        override = string_value(object_property(config, "baseURL"))[0]
        base = override or base
        if url is not None:
            if base and not url.startswith(("http://", "https://")):
                url = base.rstrip("/") + "/" + url.lstrip("/")
        add(self.result, "requests", ApiRequest(
            method=method, url=url, dynamic=dynamic, line=at, caller=scope,
            client=clip(client), confidence=confidence, basis=basis))

    def _jsx(self, node: Node, scope: str | None, names: Scope) -> None:
        name = node.child_by_field_name("name")
        element = text(name)
        if element[:1].isupper() or "." in element:
            binding, receiver_type = self.bindings.describe(element, names)
            add(self.result, "calls", CallRef(
                callee=element, line=line(node), caller=scope, kind="render",
                binding=binding, receiver_type=receiver_type))
        for attribute in node.named_children:
            if attribute.type != "jsx_attribute" or len(attribute.named_children) < 2:
                continue
            event = text(attribute.named_children[0])
            holder = attribute.named_children[1]
            if not (event.startswith("on") and event[2:3].isupper()):
                continue
            if holder.type != "jsx_expression" or not holder.named_children:
                continue
            expression = holder.named_children[0]
            if expression.type in ("identifier", "member_expression"):
                handlers = [callee_name(expression)]
            else:  # inline function or wrapper such as handleSubmit(save)
                handlers = []
                for inner in islice(descendants(expression), _MAX_JSX_NODES):
                    if inner.type == "call_expression" and len(handlers) < 20:
                        handlers.append(callee_name(inner.child_by_field_name("function")))
                        handlers += [callee_name(a) for a in arguments(inner)
                                     if a.type == "identifier"
                                     and text(a) in self.local_names]
            # Inline functions have their own parameter scope.
            inner_scope = self.scopes.get(expression.id, names)
            described = [self.bindings.describe(h, inner_scope) for h in handlers]
            add(self.result, "ui_events", UiEvent(
                element=element, event=event, handlers=handlers,
                bindings=[d[0] for d in described],
                receiver_types=[d[1] for d in described],
                line=line(attribute), component=scope))

    def _export_name(self, name: str, node: Node, local: str | None = None) -> None:
        if name:
            add(self.result, "exports", ExportRef(name=name, line=line(node), local=local))

    @staticmethod
    def _plain_name(node: Node | None) -> str | None:
        if node is not None and node.type in ("identifier", "shorthand_property_identifier"):
            return text(node)
        return None

    def _export(self, node: Node) -> None:
        if any(child.type == "default" for child in node.children):
            declaration = node.child_by_field_name("declaration")
            local = None
            if declaration is not None:
                local = text(declaration.child_by_field_name("name")) or None
            else:
                value = node.child_by_field_name("value")
                if value is not None:
                    name = value.child_by_field_name("name")
                    local = self._plain_name(value) or (text(name) or None)
            self._export_name("default", node, local)
            return
        declaration = node.child_by_field_name("declaration")
        clause = child_of_type(node, "export_clause")
        if declaration is not None:
            name = declaration.child_by_field_name("name")
            if name is not None:
                self._export_name(text(name), node, text(name))
            for child in declaration.named_children:
                if child.type == "variable_declarator":
                    for local in pattern_names(child.child_by_field_name("name")):
                        self._export_name(local, node, local)
        elif clause is not None:
            for item in clause.named_children:
                if item.type == "export_specifier":
                    alias = item.child_by_field_name("alias")
                    original = item.child_by_field_name("name")
                    self._export_name(
                        text(alias or original), node,
                        None if node.child_by_field_name("source") else text(original))
        elif node.child_by_field_name("source") is not None:
            namespace = child_of_type(node, "namespace_export")
            self._export_name(
                text(namespace.named_children[0]) if namespace is not None else "*", node)

    def _commonjs_export(self, node: Node) -> None:
        left = node.child_by_field_name("left")
        if left is None or left.type != "member_expression":
            return
        target = callee_name(left)
        if target == "module.exports":
            right = node.child_by_field_name("right")
            if right is not None and right.type == "object":
                for child in right.named_children:
                    key = child.child_by_field_name("key") if child.type == "pair" else child
                    if child.type in ("pair", "shorthand_property_identifier",
                                      "method_definition"):
                        value = child.child_by_field_name("value")
                        self._export_name(
                            text(key.child_by_field_name("name") or key), child,
                            self._plain_name(value if child.type == "pair" else child))
            else:
                self._export_name("default", node, self._plain_name(right))
        elif target.rpartition(".")[0] in ("module.exports", "exports"):
            self._export_name(target.split(".")[-1], node,
                              self._plain_name(node.child_by_field_name("right")))

    def run(self, source: str, grammar: Language) -> FileAnalysis:
        root = parse(source, grammar)
        record_errors(root, self.result)
        self.collect_context(root)
        self.walk(root)
        self.result.instances = instance_table(
            [self.bindings.root, *self.scopes.values()])
        return finish(self.result)


def analyze_javascript(path: str, source: str) -> FileAnalysis:
    return JavaScriptFile(path).run(source, JAVASCRIPT)
