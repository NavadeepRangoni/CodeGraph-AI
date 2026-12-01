from textwrap import dedent

from app.analysis.models import FileAnalysis
from app.analysis.python_analyzer import analyze_python


def run(code: str) -> FileAnalysis:
    return analyze_python("m.py", dedent(code))


def test_symbols_inheritance_calls_and_lines() -> None:
    result = run(
        """\
        from base import Base
        __all__ = ["Service"]

        class Service(Base):
            @staticmethod
            async def load(key):
                def inner():
                    helper(key)
                return await inner()
        """
    )

    assert [(s.kind, s.qualified_name, s.line) for s in result.symbols] == [
        ("class", "Service", 4), ("method", "Service.load", 6),
        ("function", "Service.load.inner", 7),
    ]
    assert result.symbols[0].bases == ["Base"]
    assert result.symbols[1].decorators == ["staticmethod"]
    assert {(c.callee, c.caller, c.line) for c in result.calls} == {
        ("helper", "Service.load.inner", 8), ("inner", "Service.load", 9)
    }
    assert [e.name for e in result.exports] == ["Service"]


def test_relative_and_aliased_imports() -> None:
    result = run("import numpy as np\nfrom ..db import session as s\n")

    assert result.imports[0].names[0].alias == "np"
    assert (result.imports[1].module, result.imports[1].level) == ("db", 2)


def test_fastapi_and_flask_routes() -> None:
    result = run(
        """\
        from fastapi import APIRouter, FastAPI
        from flask import Blueprint
        router = APIRouter(prefix="/users")
        bp = Blueprint("a", __name__, url_prefix="/admin")
        app = FastAPI()
        app.include_router(router, prefix="/api")

        @router.get("/{user_id}")
        def read(user_id): ...

        @bp.route("/login", methods=["GET", "POST"])
        def login(): ...
        """
    )

    assert [(r.method, r.path, r.handler, r.confidence) for r in result.routes] == [
        ("GET", "/users/{user_id}", "read", "high"),
        ("GET", "/admin/login", "login", "high"),
        ("POST", "/admin/login", "login", "high"),
    ]
    mount = result.router_mounts[0]
    assert (mount.parent, mount.child, mount.prefix) == ("app", "router", "/api")


def test_django_routes() -> None:
    result = run(
        'from django.urls import path, include\nurlpatterns = [path("a/", views.a),'
        ' path("api/", include("shop.urls"))]\n'
    )

    assert [(r.path, r.handler) for r in result.routes] == [("/a/", "views.a")]
    assert result.router_mounts[0].child == "shop.urls"


def test_lookalikes_are_not_reported() -> None:
    result = run(
        """\
        import patch_library
        cache.get("/key")
        settings.connect()
        def load(): ...
        load()
        model.fit(x)
        text.encode()

        @mock.patch("os.path")
        def test(): ...
        """
    )

    assert result.routes == result.requests == result.signals == []


def test_http_requests() -> None:
    result = run(
        """\
        import requests, httpx
        requests.get("https://user:pw@example.com/a?token=abc")
        async def f(uid):
            async with httpx.AsyncClient() as client:
                await client.post(f"/users/{uid}")
        requests.request("delete", build_url())
        """
    )

    assert [(r.method, r.url, r.dynamic) for r in result.requests] == [
        ("GET", "https://example.com/a?…", False),
        ("POST", "/users/{uid}", True),
        ("DELETE", None, True),
    ]


def test_database_and_model_signals() -> None:
    result = run(
        """\
        import joblib, torch
        from sqlalchemy import create_engine
        from sklearn.linear_model import LogisticRegression
        from sentence_transformers import SentenceTransformer

        engine = create_engine("postgresql://admin:hunter2@db/app")
        model = joblib.load("model.joblib")
        encoder = SentenceTransformer("mini")

        def train(x, y):
            clf = LogisticRegression()
            clf.fit(x, y)
            clf.predict(x)
            encoder.encode("hi")
            loss.backward()
        """
    )

    assert [(s.kind, s.line, s.confidence) for s in result.signals] == [
        ("database", 6, "high"), ("model_load", 7, "high"), ("model_load", 8, "high"),
        ("model_train", 12, "medium"), ("model_inference", 13, "medium"),
        ("model_inference", 14, "medium"), ("model_train", 15, "medium"),
    ]
    assert result.signals[1].resource == "model.joblib"
    assert "hunter2" not in result.model_dump_json()


def test_syntax_error_is_reported() -> None:
    result = run("def broken(:\n")

    assert result.status == "failed"
    assert result.errors[0].startswith("Line 1")


def test_deeply_chained_expression_does_not_recurse() -> None:
    result = run("x = a" + ".b()" * 3000 + "\n")

    assert result.status in ("ok", "failed")
    assert not any("Analyzer error" in e for e in result.errors)


def test_lists_are_capped() -> None:
    result = run("f()\n" * 3500)

    assert len(result.calls) == 3000 and result.truncated
