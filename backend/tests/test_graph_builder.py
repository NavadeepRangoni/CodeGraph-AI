"""Graph construction: correct edges, honest status labels, no invented links."""

from datetime import datetime, timezone
from textwrap import dedent

import pytest

from app.analysis.models import ProjectAnalysis
from app.analysis.parser import parse_source
from app.graph.graph_builder import GraphBuilder
from app.graph.models import Edge, Graph
from app.ingestion.language_detector import detect_language
from app.models import FileEntry, ProjectDetail, SkipReport


def build(files: dict[str, str]) -> Graph:
    now = datetime.now(timezone.utc)
    entries = [FileEntry(path=p, size=len(c), language=detect_language(p), lines=1,
                         is_config=False) for p, c in files.items()]
    project = ProjectDetail(
        id="0" * 32, name="t", source="zip", created_at=now, file_count=len(files),
        total_bytes=1, languages={}, frameworks=[], dependencies={}, config_files=[],
        warnings=[], skipped=SkipReport(), files=entries)
    results = [parse_source(e.path, e.language, dedent(files[e.path]))
               for e in entries if e.language in ("Python", "JavaScript", "TypeScript", "Java")]
    analysis = ProjectAnalysis(
        project_id=project.id, schema_version=2, analyzed_at=now,
        files_analyzed=len(results), status_counts={}, totals={}, unsupported={},
        warnings=[], files=results)
    return GraphBuilder(project, analysis).build()


def short(node_id: str) -> str:
    return node_id.split(":", 1)[1]


def edges(graph: Graph, kind: str) -> set[tuple[str, str, str]]:
    return {(short(e.source), short(e.target), e.status.value)
            for e in graph.edges if e.type.value == kind}


def only(graph: Graph, kind: str) -> Edge:
    found = [e for e in graph.edges if e.type.value == kind]
    assert len(found) == 1, found
    return found[0]


def test_structure_and_definitions() -> None:
    graph = build({"a/b/m.py": "class C:\n    def f(self): pass\n", "README.md": "x"})

    assert ("a/b", "a/b/m.py", "VERIFIED") in edges(graph, "CONTAINS")
    assert ("a/b/m.py::C", "a/b/m.py::C.f", "VERIFIED") in edges(graph, "DEFINES")
    assert {n.type.value for n in graph.nodes} == {
        "project", "folder", "file", "class", "function"}
    assert len({e.id for e in graph.edges}) == len(graph.edges)


def test_python_imports_and_calls_across_files() -> None:
    graph = build({
        "pkg/__init__.py": "from .impl import work\n",
        "pkg/impl.py": "def work(): pass\n",
        "pkg/tools.py": "class Tool:\n    def run(self): pass\n",
        "main.py": """\
            import pkg.impl
            from pkg import work
            from pkg.tools import Tool as T
            def go():
                work()
                pkg.impl.work()
                tool = T()
                tool.run()
            """,
    })

    calls = edges(graph, "CALLS")
    assert ("main.py::go", "pkg/impl.py::work", "VERIFIED") in calls
    assert ("main.py::go", "pkg/tools.py::Tool", "VERIFIED") in calls
    assert ("main.py::go", "pkg/tools.py::Tool.run", "INFERRED") in calls
    assert ("main.py", "pkg/tools.py", "VERIFIED") in edges(graph, "IMPORTS")


def test_parameters_and_unknown_objects_are_never_verified() -> None:
    graph = build({"m.py": """\
        def save(): pass
        def a(save):
            save()
        def b(thing):
            thing.save()
        def c(x):
            x.append(1)
            print(x)
        """})

    assert edges(graph, "CALLS") == {
        ("m.py::a", "save", "UNRESOLVED"), ("m.py::b", "thing.save", "UNRESOLVED")}


def test_self_inheritance_and_scopes() -> None:
    graph = build({"m.py": """\
        from lib import Base
        class A(Base):
            def helper(self): pass
        class B(A):
            def run(self):
                self.helper()
                self.own()
            def own(self): pass
        def outer():
            def inner(): pass
            inner()
        """})

    calls = edges(graph, "CALLS")
    assert ("m.py::B.run", "m.py::B.own", "VERIFIED") in calls
    assert ("m.py::B.run", "m.py::A.helper", "INFERRED") in calls
    assert ("m.py::outer", "m.py::outer.inner", "VERIFIED") in calls
    assert ("m.py::B", "m.py::A", "VERIFIED") in edges(graph, "INHERITS")
    assert ("m.py::A", "lib.Base", "VERIFIED") in edges(graph, "INHERITS")


def test_javascript_modules_exports_and_react() -> None:
    graph = build({
        "web/api.js": "export default function save() {}\nexport const load = () => 1;\n",
        "web/index.js": 'export * from "./api";\n',
        "web/legacy.js": "function old() {}\nmodule.exports = { renamed: old };\n",
        "web/Card.tsx": "export function Card() { return <div/>; }\n",
        "web/App.tsx": """\
            import persist from "./api.js";
            import { load } from "./index";
            import { Card } from "./Card";
            import React from "react";
            const legacy = require("./legacy");
            import gone from "./missing";
            export function App(props) {
              persist(); load(); legacy.renamed(); props.onDone();
              return <Card><b onClick={persist}/><i onClick={props.onSave}/></Card>;
            }
            """,
    })

    calls = edges(graph, "CALLS")
    for target in ("web/api.js::save", "web/api.js::load", "web/legacy.js::old"):
        assert ("web/App.tsx::App", target, "VERIFIED") in calls
    assert ("web/App.tsx::App", "web/Card.tsx::Card", "VERIFIED") in edges(graph, "RENDERS")
    assert edges(graph, "HANDLES_EVENT") == {
        ("web/App.tsx::App", "web/api.js::save", "VERIFIED")}
    assert ("web/App.tsx", "./missing", "UNRESOLVED") in edges(graph, "IMPORTS")


def test_java_types() -> None:
    graph = build({
        "s/Repo.java": "package s; public interface Repo { void find(); }",
        "s/Service.java": """\
            package s;
            public class Service {
              private Repo repo;
              void run() { repo.find(); this.log(); new Helper(); }
              void log() {}
            }
            """,
        "s/Helper.java": "package s; public class Helper {}",
    })

    calls = edges(graph, "CALLS")
    assert ("s/Service.java::Service.run", "s/Repo.java::Repo.find", "INFERRED") in calls
    assert ("s/Service.java::Service.run", "s/Service.java::Service.log", "VERIFIED") in calls
    assert ("s/Service.java::Service.run", "s/Helper.java::Helper", "VERIFIED") in calls


def test_fastapi_prefix_across_files_and_request_matching() -> None:
    graph = build({
        "app/__init__.py": "",
        "app/users.py": """\
            from fastapi import APIRouter
            router = APIRouter(prefix="/users")
            @router.get("/{user_id}")
            def read(user_id): pass
            @router.get("/me")
            def me(): pass
            """,
        "app/main.py": """\
            from fastapi import FastAPI
            from app import users
            app = FastAPI()
            app.include_router(users.router, prefix="/api")
            """,
        "web/c.js": """\
            export const a = () => fetch("/api/users/me");
            export const b = (id) => fetch(`/api/users/${id}`);
            export const c = () => fetch("/api/users/7", { method: "DELETE" });
            export const d = () => fetch("https://other.example.com/api/users/me");
            export const e = (u) => fetch(u);
            """,
    })

    exposed = edges(graph, "EXPOSES_API")
    assert ("app/users.py::me", "GET /api/users/me@app/users.py:5", "VERIFIED") in exposed
    called = {(short(e.source).split("::")[1], e.status.value,
               e.target.split("@")[0]) for e in graph.edges if e.type.value == "CALLS_API"}
    assert ("a", "INFERRED", "api:GET /api/users/me") in called
    assert ("b", "INFERRED", "api:GET /api/users/{user_id}") in called
    assert {(s, status) for s, status, _ in called if s in "cde"} == {
        ("c", "UNRESOLVED"), ("d", "UNRESOLVED"), ("e", "UNRESOLVED")}
    assert not any(e.type.value == "CALLS_API" and e.status.value == "VERIFIED"
                   for e in graph.edges)


def test_ambiguous_routes_are_not_guessed() -> None:
    server = 'from fastapi import FastAPI\napp = FastAPI()\n@app.get("/x")\ndef x(): pass\n'
    graph = build({"one/s.py": server, "two/s.py": server,
                   "c.py": 'import requests\nrequests.get("/x")\n'})

    edge = only(graph, "CALLS_API")
    assert edge.status.value == "UNRESOLVED"
    assert "several routes" in edge.evidence


def test_express_router_in_another_file() -> None:
    graph = build({
        "routes/users.js": """\
            const router = require("express").Router();
            const ctrl = require("../ctrl");
            router.get("/list", ctrl.list);
            module.exports = router;
            """,
        "ctrl.js": "exports.list = list;\nfunction list(req, res) {}\n",
        "server.js": """\
            const express = require("express");
            const users = require("./routes/users");
            const app = express();
            app.use("/api/users", users);
            """,
    })

    edge = only(graph, "EXPOSES_API")
    assert short(edge.target).startswith("GET /api/users/list@")
    assert short(edge.source) == "ctrl.js::list"


def test_database_and_model_edges() -> None:
    graph = build({"ml.py": """\
        import joblib, sqlite3
        model = joblib.load("m.joblib")
        def predict(x):
            sqlite3.connect("db")
            return model.predict(x)
        """})

    assert only(graph, "LOADS_MODEL").status.value == "VERIFIED"
    used = only(graph, "USES_MODEL")
    assert (used.status.value, short(used.target)) == ("INFERRED", "m.joblib")
    assert only(graph, "CONNECTS_TO_DATABASE").line == 4


def test_repeated_calls_merge_into_one_edge() -> None:
    graph = build({"m.py": "def f(): pass\ndef g():\n    f()\n    f()\n"})

    edge = only(graph, "CALLS")
    assert (edge.line, edge.occurrences, edge.lines) == (3, 2, [4])


@pytest.mark.parametrize("kind", ["VERIFIED", "INFERRED", "UNRESOLVED"])
def test_every_edge_references_existing_nodes(kind: str) -> None:
    graph = build({"m.py": "from x import y\nimport z\ndef f(a):\n    a.f()\n    y()\n"})
    ids = {n.id for n in graph.nodes}

    assert all(e.source in ids and e.target in ids and e.evidence for e in graph.edges)
