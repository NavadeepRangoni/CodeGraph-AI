"""Regression tests for problems found during the Phase 3 accuracy review."""

import time
from textwrap import dedent

import pytest

from app.analysis.models import FileAnalysis
from app.analysis.parser import parse_source
from app.analysis.text import clean_url


def run(language: str, code: str, path: str = "m") -> FileAnalysis:
    return parse_source(path, language, dedent(code))


def test_names_do_not_leak_between_javascript_scopes() -> None:
    result = run("JavaScript", """\
        import axios from "axios";
        function a() { const api = axios.create({ baseURL: "https://x.com" }); }
        function b() { const api = new Map(); return api.get("/user"); }
        function c(api) { api.delete(1); }
        function d({ fetch }) { fetch("users"); }
        function e() { const { fetch } = useStore(); fetch("x"); }
        """)

    assert result.requests == []


def test_scoped_client_is_still_found() -> None:
    result = run("JavaScript", """\
        import axios from "axios";
        class A {
          constructor() { this.http = axios.create({ baseURL: "/v1" }); }
          load() { return this.http.get("/items"); }
        }
        let late;
        late = axios.create({ baseURL: "/v2" });
        late.get("/x");
        """)

    assert [(r.url, r.confidence) for r in result.requests] == [
        ("/v1/items", "high"), ("/v2/x", "high")]


def test_names_do_not_leak_between_python_scopes() -> None:
    result = run("Python", """\
        import requests
        from joblib import load
        from sqlite3 import connect

        def a():
            s = requests.Session()
        def b():
            s = {}
            s.get("name")
        def c(requests):
            requests.get("k")
        def d(connect):
            connect("a")
        def load(x):
            return x
        load("cfg.json")

        class One:
            def __init__(self):
                self.client = requests.Session()
        class Two:
            def __init__(self):
                self.client = {}
            def go(self):
                self.client.get("k")
        """)

    assert result.requests == result.signals == []


def test_python_attribute_client_is_found() -> None:
    result = run("Python", """\
        import httpx
        class Api:
            def __init__(self):
                self.client = None
                self.client = httpx.Client()
            def go(self):
                self.client.get("/x")
        """)

    assert [r.url for r in result.requests] == ["/x"]


def test_java_variables_are_scoped_and_feign_is_outbound() -> None:
    result = run("Java", """\
        import org.springframework.web.client.RestTemplate;
        import org.springframework.web.bind.annotation.GetMapping;
        class A {
          void a(RestTemplate t) {}
          void b() { var t = new HashMap<String, String>(); t.put("k", "v"); }
        }
        @FeignClient
        interface U { @GetMapping("/users/{id}") String get(String id); }
        """)

    assert result.routes == []
    assert [(r.client, r.url) for r in result.requests] == [("FeignClient", "/users/{id}")]


def test_ml_methods_need_a_visible_model_origin() -> None:
    result = run("Python", """\
        import sklearn
        import joblib
        from PIL import Image
        def f(layout, img, self):
            layout.fit(img)
            self.predict()
        model = joblib.load("m.joblib")
        model.predict([[1]])
        """)

    assert [(s.kind, s.line) for s in result.signals] == [
        ("model_load", 7), ("model_inference", 8)]


def test_middleware_and_other_objects_are_not_routes_or_mounts() -> None:
    script = run("JavaScript", """\
        const express = require("express");
        const app = express();
        app.use("/api", requireAuth);
        app.use("/api", rateLimit());
        app.use("/static", express.static("x"));
        app.use("/u", require("./routes/users"));
        """)
    python = run("Python", """\
        import fastapi, respx
        cache = {}
        @respx.get("/users")
        def a(): ...
        @cache.delete("")
        def b(): ...
        """)

    assert [m.prefix for m in script.router_mounts] == ["/u"]
    assert python.routes == []


def test_framework_name_comes_from_the_import() -> None:
    result = run("JavaScript", 'const app = require("fastify")();\napp.get("/x", h);\n')

    assert result.routes[0].framework == "Fastify"


def test_exports_are_precise() -> None:
    result = run("TypeScript", """\
        export namespace N { export const inner = 1 }
        declare module "x" { export function ghost(): void }
        export const { a, b: c } = obj;
        module.exports.deep.er = 1;
        """)

    assert [e.name for e in result.exports if e.name != "N"] == ["a", "c"]


@pytest.mark.parametrize("language, code", [
    ("JavaScript", 'fetch("/a")\n  .then(x)\n  .catch(y);\n'),
    ("Python", "a\\\n.update()\\\n.save()\n"),
])
def test_multiline_chain_line_numbers(language: str, code: str) -> None:
    lines = {c.callee.split(".")[-1]: c.line for c in run(language, code).calls}

    assert sorted(lines.values()) == ([1, 2, 3] if language == "JavaScript" else [2, 3])


def test_old_mac_line_endings() -> None:
    result = parse_source("m.js", "JavaScript", "a();\rb();\r")

    assert [c.line for c in result.calls] == [1, 2]


@pytest.mark.parametrize("url", [
    "https://admin:" + "p" * 250 + "@db.example.com/x",
    "https://admin:pa/ssSECRET@h.com/x",
    "https://admin:pa#ssSECRET@h.com/x",
    "//admin:SECRET@h.com/x",
    "https://h.com/cb#access_token=SECRET",
    "https://h.com/cb?key=SECRET",
])
def test_credentials_are_removed(url: str) -> None:
    assert "SECRET" not in clean_url(url) and "ppp" not in clean_url(url)
    for language, code in (
        ("Python", f'import requests\nrequests.get("{url}")\n'),
        ("JavaScript", f'fetch("{url}");\nimport u from "{url}";\n'),
    ):
        stored = parse_source("m", language, code).model_dump_json()
        assert "SECRET" not in stored and "ppp" not in stored


def test_ordinary_urls_are_unchanged() -> None:
    for url in ("http://localhost:8000/a", "/users/{id}", "http://{host}:{port}/a",
                "https://h.com:443/@me"):
        assert clean_url(url) == url


def test_huge_names_do_not_inflate_results() -> None:
    result = run("Python", "class " + "A" * 100_000 + ":\n" + "    f()\n" * 3000)

    assert len(result.model_dump_json()) < 2_000_000


def test_unsaveable_method_name_is_made_safe() -> None:
    result = run("Python", """\
        from flask import Flask
        app = Flask(__name__)
        @app.route("/x", methods=["\\ud800"])
        def f(): pass
        """)

    assert result.model_dump_json()


@pytest.mark.parametrize("language, code", [
    ("JavaScript", '"a"' + ".b()" * 15_000 + ";"),
    ("JavaScript", "x = " + "<a onClick={()=>" * 5_000 + "1" + "}/>" * 5_000 + ";"),
    ("JavaScript", "class A{\n" + "/**/\n" * 20_000 + "m(){}\n" * 5_000 + "}"),
    ("Python", "".join(f"import m{i}\n" for i in range(5_000)) + "x.fit()\n" * 5_000),
    ("Java", "import org.springframework.x;\n@RequestMapping({" + '"a",' * 2_000
     + '"b"})\nclass C { @RequestMapping({' + '"a",' * 2_000 + '"b"}) void f(){} }'),
], ids=["chain", "nested-jsx", "comments", "imports", "mappings"])
def test_hostile_files_finish_quickly(language: str, code: str) -> None:
    started = time.perf_counter()

    result = parse_source("m", language, code)

    assert time.perf_counter() - started < 8
    assert not any("Analyzer error" in e for e in result.errors)
