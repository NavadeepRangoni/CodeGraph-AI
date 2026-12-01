"""VERIFIED must never be wrong, and hostile projects must stay fast."""

import time

from tests.test_graph_builder import build, edges, only, short


def test_unmounted_router_path_is_not_verified() -> None:
    graph = build({"h.py": """\
        from fastapi import APIRouter
        router = APIRouter()
        @router.get("/health")
        def health(): pass
        """, "main.py": """\
        from fastapi import FastAPI
        import h
        app = FastAPI()
        for module in (h,):
            app.include_router(module.router, prefix="/api")
        """})

    assert only(graph, "EXPOSES_API").status.value == "INFERRED"


def test_app_routes_stay_verified() -> None:
    graph = build({"m.py": """\
        from fastapi import FastAPI
        app = FastAPI()
        @app.get("/a")
        def a(): pass
        """})

    assert only(graph, "EXPOSES_API").status.value == "VERIFIED"


def test_same_name_imported_differently_is_not_guessed() -> None:
    graph = build({
        "x.py": "def f(): pass\n", "y.py": "def f(): pass\n",
        "m.py": """\
            def a():
                from x import f
                f()
            def b():
                from y import f
                f()
            """,
    })

    assert not [e for e in edges(graph, "CALLS") if e[2] == "VERIFIED"]


def test_sibling_file_does_not_shadow_standard_library_in_a_package() -> None:
    graph = build({"pkg/__init__.py": "", "pkg/json.py": "def dumps(x): pass\n",
                   "pkg/m.py": "import json\ndef f():\n    json.dumps(1)\n"})

    assert ("pkg/m.py", "pkg/json.py", "VERIFIED") not in edges(graph, "IMPORTS")
    assert not [e for e in edges(graph, "CALLS") if e[1].startswith("pkg/json.py")]


def test_unexported_script_function_is_not_linked() -> None:
    graph = build({"a.js": "function secret() {}\nexport function open() {}\n",
                   "b.js": 'import { secret, open } from "./a";\nsecret();\nopen();\n'})

    calls = edges(graph, "CALLS")
    assert ("b.js", "a.js::open", "VERIFIED") in calls
    assert ("b.js", "a.js::secret", "VERIFIED") not in calls


def test_object_method_does_not_capture_a_plain_call() -> None:
    graph = build({"a.js": """\
        const api = { list() {} };
        function list() {}
        function go() { list(); }
        """})

    targets = [e for e in graph.edges if e.type.value == "CALLS"]
    assert [(e.status.value, e.line) for e in targets] != []
    lines = {n.id: n.line for n in graph.nodes}
    assert all(e.status.value != "VERIFIED" or lines[e.target] == 2 for e in targets)


def test_nested_sibling_base_class() -> None:
    graph = build({"m.py": "class O:\n    class A: pass\n    class B(A): pass\n"})

    assert ("m.py::O.B", "m.py::O.A", "VERIFIED") in edges(graph, "INHERITS")


def timed(files: dict[str, str]) -> float:
    started = time.perf_counter()
    build(files)
    return time.perf_counter() - started


def test_star_reexport_fanout_is_fast() -> None:
    count = 60
    files = {f"m{i}.js": "".join(f'export * from "./m{j}";\n' for j in range(count))
             for i in range(count)}
    files["use.js"] = 'import { nothing } from "./m0";\nnothing();\n'

    assert timed(files) < 15


def test_deep_diamond_inheritance_is_fast() -> None:
    code = "class C0: pass\n" + "".join(
        f"class C{i}(" + ",".join(f"C{j}" for j in range(max(0, i - 5), i)) + "): pass\n"
        for i in range(1, 60))
    code += "def f():\n    x = C59()\n" + "    x.nothing()\n" * 2000

    assert timed({"m.py": code}) < 15


def test_many_imports_and_calls_are_fast() -> None:
    code = "".join(f"import a.m{i}\n" for i in range(3000)) + "a.m1.f()\n" * 3000

    assert timed({"m.py": code}) < 15


def test_many_routes_and_requests_are_fast() -> None:
    server = "from fastapi import FastAPI\napp = FastAPI()\n" + "".join(
        f'@app.get("/r/{{p{i}}}")\ndef f{i}(): pass\n' for i in range(2900))
    client = "import requests\n" + "".join(
        f'requests.get("/r/{i}")\n' for i in range(2900))

    assert timed({"s.py": server, "c.py": client}) < 20


def test_unmounted_api_router_may_be_missing_a_prefix() -> None:
    graph = build({"r.py": "from fastapi import APIRouter\nrouter = APIRouter()\n"
                           "@router.get('/items')\ndef items(): pass\n"})

    assert [e[2] for e in edges(graph, "EXPOSES_API")] == ["INFERRED"]
