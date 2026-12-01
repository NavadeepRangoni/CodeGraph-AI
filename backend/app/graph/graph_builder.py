"""Turn per-file facts into one directed graph of typed relationships."""

import posixpath
from collections import Counter, defaultdict
from datetime import datetime, timezone

from app.analysis.models import ApiRoute, Confidence, FileAnalysis, ProjectAnalysis
from app.graph.api_matcher import ApiMatcher, Endpoint
from app.graph.models import Edge, EdgeType, Graph, Node, NodeType, Status
from app.graph.resolver import CLASS_KINDS, STEP_BUDGET as _STEP_LIMIT, Resolver, Target
from app.models import ProjectDetail

MAX_EDGES = 200_000
_MAX_PREFIXES = 20
# Router objects that are the application itself, so their paths are complete.
_APPLICATIONS = frozenset({"fastapi.FastAPI", "flask.Flask", "express", "fastify"})
_RANK = {"high": 2, "medium": 1, "low": 0}
RouterKey = tuple[str, str]  # (file, router variable)


class GraphBuilder:
    def __init__(self, project: ProjectDetail, analysis: ProjectAnalysis) -> None:
        self.project = project
        self.files = analysis.files
        self.resolver = Resolver(analysis.files, [f.path for f in project.files])
        self.nodes: dict[str, Node] = {}
        self.edges: dict[tuple[str, str, EdgeType, Status], Edge] = {}
        self.symbol_ids: dict[tuple[str, str], str] = {}
        self.stats: Counter[str] = Counter()
        self.warnings: list[str] = []

    # ---- primitives ----------------------------------------------------------

    def node(self, node_id: str, kind: NodeType, label: str, **fields: object) -> str:
        if node_id not in self.nodes:
            self.nodes[node_id] = Node(id=node_id, type=kind, label=label, **fields)
        return node_id

    def edge(
        self, source: str, target: str, kind: EdgeType, path: str | None,
        line: int | None, evidence: str, status: Status = Status.VERIFIED,
        confidence: Confidence = "high",
    ) -> None:
        key = (source, target, kind, status)
        existing = self.edges.get(key)
        if existing:
            existing.occurrences += 1
            if line and line != existing.line and line not in existing.lines:
                if len(existing.lines) < 20:
                    existing.lines.append(line)
            return
        if len(self.edges) >= MAX_EDGES:
            self.stats["edges_dropped"] += 1
            return
        self.edges[key] = Edge(
            id=f"e{len(self.edges) + 1}", source=source, target=target, type=kind,
            source_file=path, line=line, confidence=confidence, status=status,
            evidence=evidence[:400])

    def symbol_id(self, path: str, qualified: str | None) -> str:
        """The node for a caller; module-level code belongs to the file."""
        return self.symbol_ids.get((path, qualified or ""), f"file:{path}")

    def target_node(self, target: Target) -> str:
        if target.kind == "symbol" and target.symbol:
            return self.symbol_id(target.path, target.symbol.qualified_name)
        if target.kind == "file":
            self._file_node(target.path)
            return f"file:{target.path}"
        if target.kind == "external":
            return self.node(f"external:{target.name}", NodeType.EXTERNAL, target.name)
        details = {"candidates": ", ".join(target.candidates)} if target.candidates else {}
        return self.node(f"unresolved:{target.name}", NodeType.UNRESOLVED, target.name,
                         details=details)

    def link(
        self, source: str, target: Target, kind: EdgeType, path: str, line: int,
        what: str,
    ) -> None:
        if target.kind == "ignored":
            return
        self.edge(source, self.target_node(target), kind, path, line,
                  f"{what}: {target.basis}", target.status, target.confidence)

    # ---- structure -----------------------------------------------------------

    def _file_node(self, path: str) -> None:
        self.node(f"file:{path}", NodeType.FILE, posixpath.basename(path), path=path)

    def structure(self) -> None:
        root = self.node(f"project:{self.project.id}", NodeType.PROJECT, self.project.name)
        for entry in self.project.files:
            parts = entry.path.split("/")
            parent = root
            for depth in range(1, len(parts)):
                folder = "/".join(parts[:depth])
                child = self.node(f"folder:{folder}", NodeType.FOLDER, parts[depth - 1],
                                  path=folder)
                if (parent, child, EdgeType.CONTAINS, Status.VERIFIED) not in self.edges:
                    self.edge(parent, child, EdgeType.CONTAINS, None if parent == root
                              else "/".join(parts[: depth - 1]), None, "folder structure")
                parent = child
            file_id = self.node(f"file:{entry.path}", NodeType.FILE, parts[-1],
                                path=entry.path, language=entry.language)
            self.edge(parent, file_id, EdgeType.CONTAINS, "/".join(parts[:-1]) or None,
                      None, "folder structure")

    def definitions(self) -> None:
        for result in self.files:
            for symbol in self.resolver.symbols[result.path].values():
                kind = NodeType.CLASS if symbol.kind in CLASS_KINDS else NodeType.FUNCTION
                node_id = f"{kind.value}:{result.path}::{symbol.qualified_name}"
                self.symbol_ids[(result.path, symbol.qualified_name)] = node_id
                self.node(node_id, kind, symbol.qualified_name, path=result.path,
                          line=symbol.line, end_line=symbol.end_line,
                          language=result.language, details={"kind": symbol.kind})
            for qualified, symbol in self.resolver.symbols[result.path].items():
                parent = qualified.rpartition(".")[0]
                self.edge(self.symbol_id(result.path, parent),
                          self.symbol_ids[(result.path, qualified)], EdgeType.DEFINES,
                          result.path, symbol.line, f"{symbol.kind} definition")

    # ---- code relationships ----------------------------------------------------

    def imports(self, result: FileAnalysis) -> None:
        source = f"file:{result.path}"
        for ref in result.imports:
            written = "." * ref.level + ref.module
            for item in ref.names or [None]:
                name = item.name if item else "*"
                if result.language in ("Python", "Java"):
                    target, _ = self.resolver.module(result.path, ref, name)
                else:
                    target = self.resolver.script_module(result.path, ref.module)
                if target.kind == "file" and target.path == result.path:
                    continue
                if target.kind == "external" and result.language == "Python":
                    target = Target("external", name=ref.module or written,
                                    basis=target.basis)
                self.link(source, target, EdgeType.IMPORTS, result.path, ref.line,
                          f"import of '{written}'")

    def inheritance(self, result: FileAnalysis) -> None:
        for symbol in result.symbols:
            if symbol.kind not in CLASS_KINDS:
                continue
            for relation, names in (("extends", symbol.bases),
                                    ("implements", symbol.implements)):
                for name in names:
                    if "?" in name or "()" in name:
                        target = Target("unresolved", name=name, status=Status.UNRESOLVED,
                                        confidence="low", basis="computed base class")
                    else:
                        # A sibling nested class is visible by its bare name.
                        outer = symbol.qualified_name.rpartition(".")[0]
                        sibling = self.resolver.symbols[result.path].get(f"{outer}.{name}")
                        if outer and sibling and sibling.kind in CLASS_KINDS:
                            target = Target("symbol", result.path, sibling,
                                            basis="defined in the same class")
                        else:
                            target = self.resolver.type_named(result.path, name)
                    self.link(self.symbol_id(result.path, symbol.qualified_name), target,
                              EdgeType.INHERITS, result.path, symbol.line,
                              f"{symbol.name} {relation} {name}")

    def calls(self, result: FileAnalysis) -> None:
        for call in result.calls:
            if call.kind == "new" and result.language == "Java":
                target = self.resolver.type_named(result.path, call.callee)
            else:
                target = self.resolver.resolve(
                    result.path, call.caller, call.callee, call.binding, call.receiver_type)
            if target.kind in ("external", "ignored"):
                self.stats[f"calls_{target.kind}"] += 1
                continue
            self.stats["calls_unresolved" if target.kind == "unresolved"
                       else "calls_resolved"] += 1
            kind = EdgeType.RENDERS if call.kind == "render" else EdgeType.CALLS
            self.link(self.symbol_id(result.path, call.caller), target, kind,
                      result.path, call.line, f"'{call.callee}' used here")

    def ui_events(self, result: FileAnalysis) -> None:
        for event in result.ui_events:
            for index, handler in enumerate(event.handlers):
                binding = event.bindings[index] if index < len(event.bindings) else "unknown"
                receiver = (event.receiver_types[index]
                            if index < len(event.receiver_types) else None)
                target = self.resolver.resolve(
                    result.path, event.component, handler, binding, receiver)
                if target.kind in ("external", "ignored"):
                    continue
                self.link(self.symbol_id(result.path, event.component), target,
                          EdgeType.HANDLES_EVENT, result.path, event.line,
                          f"{event.event} on <{event.element}> refers to '{handler}'")

    # ---- HTTP ------------------------------------------------------------------

    def _mounts(self) -> tuple[dict[RouterKey, list[tuple[RouterKey, str, Status]]], int]:
        """child router -> [(parent router, prefix, status)], and failures."""
        mounts: dict[RouterKey, list] = defaultdict(list)
        failed = 0
        for result in self.files:
            for mount in result.router_mounts:
                child = self._router(result, mount.child)
                if child is None:
                    failed += 1
                    continue
                key, status = child
                mounts[key].append(((result.path, mount.parent), mount.prefix, status))
        return mounts, failed

    def _router(self, result: FileAnalysis, written: str) -> tuple[RouterKey, Status] | None:
        """Which (file, variable) does a mounted router expression refer to?"""
        path = result.path
        members: list[str] = []
        entries = self.resolver.imports[path].get(written.split(".")[0])
        if result.language != "Python" and written.startswith("."):
            module = self.resolver.script_module(path, written)
        elif result.language == "Python" and written not in result.instances and not entries:
            # Django: include("shop.urls")
            module = self.resolver.python_file(path, 0, written.split("."))
            members = ["urlpatterns"]
        elif entries:
            ref, name = entries[0]
            module, members = self.resolver.module(path, ref, name)
            members = [*members, *written.split(".")[1:]]
        elif written in result.instances:
            return (path, written), Status.VERIFIED
        else:
            return None
        if module.kind != "file" or module.path not in self.resolver.files:
            return None
        target = self.resolver.files[module.path]
        variable = members[0] if members else "default"
        if variable == "default":
            exported = next((e.local for e in target.exports
                             if e.name == "default" and e.local), None)
            routers = {r.router for r in target.routes if r.router}
            if exported:
                variable = exported
            elif len(routers) == 1:
                variable = routers.pop()
            else:
                return None
        return (module.path, variable), module.status

    def _prefixes(
        self, key: RouterKey, mounts: dict, seen: frozenset[RouterKey]
    ) -> list[tuple[str, Status]]:
        if key not in mounts or key in seen or len(seen) > 5:
            return [("", Status.VERIFIED)]
        found: list[tuple[str, Status]] = []
        for parent, prefix, status in mounts[key]:
            for above, above_status in self._prefixes(parent, mounts, seen | {key}):
                weakest = Status.INFERRED if Status.INFERRED in (status, above_status) \
                    else Status.VERIFIED
                joined = "/".join(p.strip("/") for p in (above, prefix) if p.strip("/"))
                found.append((joined, weakest))
                if len(found) >= _MAX_PREFIXES:
                    return found
        return found

    def _handler(self, result: FileAnalysis, route: ApiRoute) -> tuple[str, bool]:
        """The node serving a route, and whether that link is certain."""
        if route.handler is None:
            return f"file:{result.path}", True
        direct = self.symbol_ids.get((result.path, route.handler))
        if route.handler_binding in (None, "inline") and direct:
            return direct, True
        target = self.resolver.resolve(
            result.path, None, route.handler, route.handler_binding)
        if target.kind == "symbol":
            return self.target_node(target), target.status == Status.VERIFIED
        return f"file:{result.path}", False

    def _complete(
        self, result: FileAnalysis, route: ApiRoute, mounts: dict
    ) -> bool:
        """Is the route's full path established, with no prefix possibly missing?"""
        if route.framework in ("Spring", "NestJS", "Django"):
            return True
        key = (result.path, route.router or "")
        for _ in range(6):
            if key not in mounts:
                return self.resolver.files[key[0]].instances.get(key[1]) in _APPLICATIONS
            if len(mounts[key]) != 1:
                return True  # every mount found is listed as its own endpoint
            key = mounts[key][0][0]
        return False

    def routes(self) -> list[Endpoint]:
        mounts, failed = self._mounts()
        if failed:
            self.warnings.append(
                f"{failed} router mount(s) could not be resolved; some API paths may "
                "be missing a prefix.")
        endpoints = []
        for result in self.files:
            for route in result.routes:
                key = (result.path, route.router or "")
                for prefix, mount_status in self._prefixes(key, mounts, frozenset()):
                    path = route.path
                    if prefix:
                        path = "/" + prefix + ("" if path == "/" else path)
                    node_id = f"api:{route.method} {path}@{result.path}:{route.line}"
                    self.node(node_id, NodeType.API_ENDPOINT, f"{route.method} {path}",
                              path=result.path, line=route.line,
                              details={"framework": route.framework,
                                       "declared_path": route.path})
                    source, certain = self._handler(result, route)
                    complete = self._complete(result, route, mounts)
                    proven = (route.confidence == "high" and certain and complete
                              and mount_status == Status.VERIFIED)
                    mounted = f"; mounted under '/{prefix}'" if prefix else ""
                    if not complete:
                        mounted += "; no mount found, so the full path may differ"
                    self.edge(source, node_id, EdgeType.EXPOSES_API, result.path, route.line,
                              route.basis + mounted,
                              Status.VERIFIED if proven else Status.INFERRED,
                              route.confidence if certain else "low")
                    endpoints.append(Endpoint(node_id, route.method, path))
        return endpoints

    def requests(self, matcher: ApiMatcher) -> None:
        for result in self.files:
            for request in result.requests:
                source = self.symbol_id(result.path, request.caller)
                match = matcher.match(request)
                seen = f"{request.client} request {request.method} {request.url or '(runtime URL)'}"
                if match.endpoint:
                    self.edge(source, match.endpoint.node_id, EdgeType.CALLS_API,
                              result.path, request.line, f"{seen}; {match.reason}",
                              Status.INFERRED, match.confidence)
                    self.stats["requests_matched"] += 1
                    continue
                label = f"{request.method} {request.url or '(runtime URL)'}"
                details = ({"candidates": ", ".join(match.candidates)}
                           if match.candidates else {})
                target = self.node(f"unresolved:api {label}", NodeType.UNRESOLVED, label,
                                   details=details)
                self.edge(source, target, EdgeType.CALLS_API, result.path, request.line,
                          f"{seen}; {match.reason}", Status.UNRESOLVED, "low")
                self.stats["requests_unmatched"] += 1

    # ---- databases and models ----------------------------------------------------

    def signals(self, result: FileAnalysis) -> None:
        loads = [s for s in result.signals if s.kind == "model_load"]
        for signal in result.signals:
            source = self.symbol_id(result.path, signal.caller)
            status = Status.VERIFIED if signal.confidence == "high" else Status.INFERRED
            if signal.kind == "database":
                target = self.node(f"database:{signal.target}", NodeType.DATABASE,
                                   signal.target, details={
                                       "note": "access through this library or interface; "
                                               "not a specific database server"})
                kind = EdgeType.CONNECTS_TO_DATABASE
            elif signal.kind == "model_load":
                target = self._model(result.path, signal.resource, signal.target, signal.line)
                kind = EdgeType.LOADS_MODEL
            else:
                kind = EdgeType.USES_MODEL
                status = Status.INFERRED
                matching = [s for s in loads if s.target == signal.origin]
                if len(matching) == 1:
                    load = matching[0]
                    target = self._model(result.path, load.resource, load.target, load.line)
                else:
                    origin = signal.origin or signal.target
                    target = self.node(f"model:{origin}", NodeType.ML_MODEL, origin)
            self.edge(source, target, kind, result.path, signal.line,
                      f"{signal.kind.replace('_', ' ')}: {signal.basis}", status,
                      signal.confidence)

    def _model(self, path: str, resource: str | None, loader: str, line: int) -> str:
        if resource:
            return self.node(f"model:{resource}", NodeType.ML_MODEL, resource,
                             details={"loader": loader})
        return self.node(f"model:{path}:{line}", NodeType.ML_MODEL,
                         f"model loaded by {loader}", path=path, line=line)

    def build(self) -> Graph:
        self.structure()
        self.definitions()
        for result in self.files:
            self.imports(result)
            self.inheritance(result)
            self.calls(result)
            self.ui_events(result)
            self.signals(result)
        self.requests(ApiMatcher(self.routes()))
        incomplete = [f.path for f in self.files if f.status != "ok" or f.truncated]
        if incomplete:
            self.warnings.append(
                f"{len(incomplete)} file(s) were only partly analysed; relationships "
                "from them may be missing.")
        if self.stats["edges_dropped"]:
            self.warnings.append("The edge limit was reached; the graph is incomplete.")
        if self.resolver.steps > _STEP_LIMIT:
            self.warnings.append(
                "Name resolution reached its limit; some relationships are unresolved.")
        edges = list(self.edges.values())
        self.stats.update(Counter(f"status_{e.status.value}" for e in edges))
        self.stats["nodes"], self.stats["edges"] = len(self.nodes), len(edges)
        return Graph(project_id=self.project.id, built_at=datetime.now(timezone.utc),
                     nodes=list(self.nodes.values()), edges=edges,
                     stats=dict(self.stats), warnings=self.warnings)
