"""Python analysis with the standard library ``ast`` module.

The code is parsed into a tree and read; it is never imported or executed.
The tree is walked with an explicit stack, so deep nesting cannot exhaust
Python's recursion limit.
"""

import ast

from app.analysis import signal_analyzer
from app.analysis.api_analyzer import HTTP_METHODS, join_paths, looks_like_url
from app.analysis.collector import add, clip, finish
from app.analysis.import_analyzer import (
    DEFINITION, LITERAL, UNKNOWN, Bindings, Scope, Value, instance_table,
)
from app.analysis.models import (
    ApiRequest, ApiRoute, CallRef, ExportRef, FileAnalysis, ImportedName,
    ImportRef, RouterMount, Signal, Symbol,
)

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_APPS = {
    "fastapi.FastAPI": "FastAPI", "fastapi.APIRouter": "FastAPI",
    "fastapi.routing.APIRouter": "FastAPI", "flask.Flask": "Flask",
    "flask.Blueprint": "Flask",
}
_HTTP_CLIENTS = frozenset(
    {"requests.Session", "requests.session", "httpx.Client", "httpx.AsyncClient",
     "aiohttp.ClientSession"}
)
_HTTP_MODULES = ("requests", "httpx")
_ROUTER_NAMES = ("app", "router", "bp", "blueprint", "api")
_LITERALS = (ast.Dict, ast.List, ast.Set, ast.Tuple, ast.DictComp, ast.ListComp,
             ast.SetComp, ast.JoinedStr)


def dotted(node: ast.AST) -> str:
    """Render ``a.b().c`` as text; unknown expressions become ``?``."""
    parts: list[str] = []
    while True:
        if isinstance(node, ast.Attribute):
            parts.append("." + node.attr)
            node = node.value
        elif isinstance(node, ast.Call):
            parts.append("()")
            node = node.func
        else:
            parts.append(node.id if isinstance(node, ast.Name) else "?")
            break
        if len(parts) > 30:
            parts.append("?")
            break
    return clip("".join(reversed(parts)))


def string_value(node: ast.AST | None) -> tuple[str | None, bool]:
    """Return (text, is_dynamic). Runtime parts appear as ``{name}``."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value, False
    if isinstance(node, ast.JoinedStr):
        pieces = []
        for value in node.values:
            if isinstance(value, ast.Constant):
                pieces.append(str(value.value))
            elif isinstance(value, ast.FormattedValue):
                name = dotted(value.value)
                pieces.append("{" + ("…" if "?" in name else name) + "}")
        return "".join(pieces), True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = node.left
        if isinstance(left, ast.Constant) and isinstance(left.value, str):
            return left.value + "{…}", True
    return None, True


def _keyword(call: ast.Call, name: str) -> ast.AST | None:
    return next((k.value for k in call.keywords if k.arg == name), None)


def _argument(call: ast.Call, index: int, name: str) -> ast.AST | None:
    if len(call.args) > index:
        return call.args[index]
    return _keyword(call, name)


class _PythonFile:
    def __init__(self, path: str) -> None:
        self.result = FileAnalysis(path=path, language="Python")
        self.bindings = Bindings()
        self.scopes: dict[int, Scope] = {}  # id of a def/class node -> its scope
        self.prefixes: dict[str, str] = {}  # router variable -> declared prefix

    # ---- first pass: what every name means, scope by scope ----------------

    def collect_context(self, tree: ast.Module) -> None:
        handled: set[int] = set()  # assignment targets already declared
        stack: list[tuple[ast.AST, Scope]] = [(tree, self.bindings.root)]
        while stack:
            node, scope = stack.pop()
            inner = scope
            if isinstance(node, (*_FUNCTIONS, ast.ClassDef, ast.Lambda)):
                if not isinstance(node, ast.Lambda):
                    scope.declare(node.name, DEFINITION)
                kind = "class" if isinstance(node, ast.ClassDef) else "function"
                inner = self.scopes[id(node)] = Scope(scope, kind)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                self._import(node, scope)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if self._assign(target, node.value, scope):
                        handled.add(id(target))
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                for item in node.items:
                    target = item.optional_vars
                    if target and self._assign(target, item.context_expr, scope):
                        handled.add(id(target))
            elif isinstance(node, ast.arg):
                scope.declare(node.arg, UNKNOWN)
            elif isinstance(node, ast.ExceptHandler) and node.name:
                scope.declare(node.name, UNKNOWN)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                if id(node) not in handled:
                    scope.declare(node.id, UNKNOWN)
            # Push in reverse so statements are visited in source order, which
            # guarantees an assignment is seen before its target name.
            for child in reversed(list(ast.iter_child_nodes(node))):
                stack.append((child, inner))

    def _import(self, node: ast.Import | ast.ImportFrom, scope: Scope) -> None:
        if isinstance(node, ast.Import):
            for alias in node.names:
                self.bindings.add_module(alias.name)
                local = alias.asname or alias.name.split(".")[0]
                scope.declare(local, Value("import", alias.name if alias.asname else local))
                add(self.result, "imports", ImportRef(
                    module=alias.name, line=node.lineno,
                    names=[ImportedName(name="*", alias=alias.asname)]))
            return
        module = node.module or ""
        if node.level == 0:
            self.bindings.add_module(module)
        for alias in node.names:
            if alias.name != "*":
                scope.declare(
                    alias.asname or alias.name,
                    Value("import", "." * node.level
                          + ".".join(part for part in (module, alias.name) if part)))
        add(self.result, "imports", ImportRef(
            module=module, level=node.level, line=node.lineno,
            names=[ImportedName(name=a.name, alias=a.asname) for a in node.names]))

    def _assign(self, target: ast.AST, value: ast.AST | None, scope: Scope) -> bool:
        if isinstance(target, ast.Attribute):
            owner = scope.nearest("class")
            if owner is None or dotted(target.value) != "self":
                return False
            scope, name = owner, dotted(target)
        elif isinstance(target, ast.Name):
            name = target.id
        else:
            return False
        if isinstance(value, ast.Await):
            value = value.value
        if value is None or (isinstance(value, ast.Constant) and value.value is None):
            scope.declare(name)
        elif isinstance(value, ast.Call):
            callee, where = dotted(value.func), scope

            def built(callee: str = callee, where: Scope = where) -> Value:
                qualified = self.bindings.resolve(callee, where)
                if qualified:
                    return Value("instance", qualified, written=callee)
                found = self.bindings.lookup(callee.split(".")[0], where)
                if found and found.kind == "definition":
                    return Value("instance", written=callee)
                return UNKNOWN

            scope.declare(name, built)
            key = "url_prefix" if callee.endswith("Blueprint") else "prefix"
            prefix = string_value(_keyword(value, key))[0]
            if prefix:
                self.prefixes[name] = prefix
        else:
            literal = isinstance(value, (*_LITERALS, ast.Constant))
            scope.declare(name, LITERAL if literal else UNKNOWN)
        return True

    # ---- second pass: symbols, calls, routes, requests -------------------

    def walk(self, tree: ast.Module) -> None:
        # Each entry: (node, enclosing name, enclosing is a class, name scope)
        stack: list[tuple[ast.AST, str | None, bool, Scope]] = [
            (tree, None, False, self.bindings.root)]
        while stack:
            node, scope, in_class, names = stack.pop()
            if isinstance(node, (*_FUNCTIONS, ast.ClassDef)):
                qualified = clip(f"{scope}.{node.name}" if scope else node.name)
                self._symbol(node, qualified, in_class, names)
                is_class = isinstance(node, ast.ClassDef)
                # Decorators, defaults and base classes run in the outer scope.
                for child in ast.iter_child_nodes(node):
                    inner = isinstance(child, ast.stmt)
                    stack.append((child, qualified if inner else scope,
                                  is_class if inner else in_class,
                                  self.scopes[id(node)] if inner else names))
                continue
            if isinstance(node, ast.Lambda):
                names = self.scopes[id(node)]
            if isinstance(node, ast.Call):
                self._call(node, scope, names)
            elif isinstance(node, ast.Assign) and scope is None:
                self._exports(node)
            for child in ast.iter_child_nodes(node):
                stack.append((child, scope, in_class, names))

    def _symbol(
        self, node: ast.stmt, qualified: str, in_class: bool, names: Scope
    ) -> None:
        decorators = getattr(node, "decorator_list", [])
        is_class = isinstance(node, ast.ClassDef)
        add(self.result, "symbols", Symbol(
            kind="class" if is_class else "method" if in_class else "function",
            name=node.name, qualified_name=clip(qualified),
            line=node.lineno, end_line=node.end_lineno or node.lineno,
            bases=[dotted(b.value if isinstance(b, ast.Subscript) else b)
                   for b in node.bases] if is_class else [],
            decorators=[dotted(d.func if isinstance(d, ast.Call) else d)
                        for d in decorators],
        ))
        if not is_class:
            for decorator in decorators:
                if isinstance(decorator, ast.Call):
                    self._route(decorator, qualified, names)

    def _route(self, call: ast.Call, handler: str, names: Scope) -> None:
        if not isinstance(call.func, ast.Attribute):
            return
        verb = call.func.attr
        if verb not in HTTP_METHODS | {"route", "api_route", "websocket"}:
            return
        receiver = dotted(call.func.value)
        argument = _argument(call, 0, "rule" if verb == "route" else "path")
        path, dynamic = string_value(argument)
        if path is None or dynamic:
            return
        value = self.bindings.lookup(receiver, names)
        constructor = self.bindings.instance(receiver, names)
        library = self.bindings.imports("fastapi", "flask", "starlette")
        router_like = receiver.split(".")[-1].lower().endswith(_ROUTER_NAMES)
        if constructor in _APPS:
            framework, confidence = _APPS[constructor], "high"
            basis = f"'{receiver}' is created from {constructor}"
        elif constructor or (value and value.kind == "literal") or not router_like:
            return  # some other object that merely has a method with this name
        elif library and (path.startswith("/") or path == ""):
            framework, confidence = library, "medium"
            basis = f"route-style decorator in a file importing {library}"
        elif path.startswith("/"):
            framework, confidence = "unknown", "low"
            basis = f"decorator name and path only; '{receiver}' is defined elsewhere"
        else:
            return
        if verb in ("route", "api_route"):
            listed = _keyword(call, "methods")
            methods = [
                item.value.upper() for item in getattr(listed, "elts", [])
                if isinstance(item, ast.Constant) and isinstance(item.value, str)
            ] or (["UNKNOWN"] if listed is not None else ["GET"])
        else:
            methods = [verb.upper()]
        prefix = self.prefixes.get(receiver, "")
        for method in methods:
            add(self.result, "routes", ApiRoute(
                method=method, path=clip(join_paths(prefix, path)), line=call.lineno,
                handler=clip(handler), router=receiver, framework=framework,
                confidence=confidence, basis=clip(basis)))

    def _call(self, node: ast.Call, scope: str | None, names: Scope) -> None:
        callee = dotted(node.func)
        if callee == "?":
            return
        # In a multi-line chain, report the line holding the method name.
        func = node.func
        line = (func.end_lineno or node.lineno) if isinstance(func, ast.Attribute) else node.lineno
        binding, receiver_type = self.bindings.describe(callee, names)
        add(self.result, "calls", CallRef(
            callee=callee, line=line, caller=scope, binding=binding,
            receiver_type=receiver_type))
        qualified = self.bindings.resolve(callee, names)
        receiver = callee.rpartition(".")[0]
        origin = (self.bindings.resolve(receiver[:-2], names) or ""
                  if receiver.endswith("()")
                  else self.bindings.instance(receiver, names))
        match = signal_analyzer.match_call(qualified) or (
            signal_analyzer.match_python_method(callee, origin))
        if (match is None and callee.endswith(".backward") and "loss" in receiver.lower()
                and self.bindings.imports("torch")):
            match = ("model_train", callee, "medium",
                     "backward() on a loss object in a file importing torch")
        if match:
            kind, target, confidence, basis = match
            resource = None
            if kind == "model_load":
                first = node.args[0] if node.args else None
                text = string_value(first)[0]
                resource = text or None
            add(self.result, "signals", Signal(
                kind=kind, target=clip(target), resource=resource, line=line,
                origin=origin or qualified,
                caller=scope, confidence=confidence, basis=clip(basis)))
        self._request(node, callee, qualified, scope, names, line)
        self._mount(node, callee)
        self._django_route(node, qualified)

    def _request(
        self, node: ast.Call, callee: str, qualified: str | None, scope: str | None,
        names: Scope, line: int,
    ) -> None:
        receiver, _, verb = callee.rpartition(".")
        constructor = self.bindings.instance(receiver, names)
        if constructor in _HTTP_CLIENTS:
            client, basis = constructor, f"'{receiver}' is created from {constructor}"
        elif qualified and qualified.rpartition(".")[0] in _HTTP_MODULES:
            client = qualified.rpartition(".")[0]
            verb = qualified.rpartition(".")[2]
            basis = f"call resolves to imported '{qualified}'"
        else:
            return
        if verb in HTTP_METHODS:
            method, url_node = verb.upper(), _argument(node, 0, "url")
        elif verb in ("request", "stream"):
            name = string_value(_argument(node, 0, "method"))[0]
            method, url_node = (name or "UNKNOWN").upper(), _argument(node, 1, "url")
        else:
            return
        if url_node is None:
            return
        url, dynamic = string_value(url_node)
        add(self.result, "requests", ApiRequest(
            method=method, url=url, dynamic=dynamic, line=line, caller=scope,
            client=client, confidence="high" if url and looks_like_url(url) else "medium",
            basis=clip(basis)))

    def _mount(self, node: ast.Call, callee: str) -> None:
        parent, _, verb = callee.rpartition(".")
        if verb not in ("include_router", "register_blueprint") or not node.args:
            return
        if not self.bindings.imports("fastapi", "flask"):
            return
        key = "prefix" if verb == "include_router" else "url_prefix"
        prefix = string_value(_keyword(node, key))[0] or ""
        add(self.result, "router_mounts", RouterMount(
            parent=parent, child=dotted(node.args[0]), prefix=clip(prefix), line=node.lineno))

    def _django_route(self, node: ast.Call, qualified: str | None) -> None:
        if qualified not in ("django.urls.path", "django.urls.re_path") or len(node.args) < 2:
            return
        path, dynamic = string_value(node.args[0])
        view = node.args[1]
        if path is None or dynamic:
            return
        if isinstance(view, ast.Call) and dotted(view.func).endswith("include"):
            child = string_value(view.args[0])[0] if view.args else None
            add(self.result, "router_mounts", RouterMount(
                parent="urlpatterns", child=clip(child or dotted(view)),
                prefix=clip(path), line=node.lineno))
            return
        add(self.result, "routes", ApiRoute(
            method="ANY", path=clip(join_paths(path)), line=node.lineno,
            handler=dotted(view), router="urlpatterns", framework="Django",
            confidence="high", basis=f"call resolves to imported '{qualified}'"))

    def _exports(self, node: ast.Assign) -> None:
        if not any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
            return
        for item in getattr(node.value, "elts", []):
            if isinstance(item, ast.Constant) and isinstance(item.value, str):
                add(self.result, "exports",
                    ExportRef(name=clip(item.value), line=item.lineno))


def analyze_python(path: str, source: str) -> FileAnalysis:
    analyzer = _PythonFile(path)
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        analyzer.result.status = "failed"
        analyzer.result.errors.append(
            clip(f"Line {error.lineno}: {error.msg} (parsed as Python 3.10)"))
        return analyzer.result
    except (ValueError, RecursionError, MemoryError) as error:
        analyzer.result.status = "failed"
        analyzer.result.errors.append(f"Could not parse: {type(error).__name__}")
        return analyzer.result
    analyzer.collect_context(tree)
    analyzer.walk(tree)
    analyzer.result.instances = instance_table(
        [analyzer.bindings.root, *analyzer.scopes.values()])
    return finish(analyzer.result)
