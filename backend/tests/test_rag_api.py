"""Indexing and the four retrieval modes, with a real ChromaDB."""

import sqlite3
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_embedder
from app.config import Settings
from app.rag.vector_store import VectorStore
from tests.rag_fakes import FakeEmbedder
from tests.test_analysis_api import demo_files, upload
from tests.test_graph_api import prepared

QUESTION = "Explain what happens when I click the Login button"


@pytest.fixture
def embedder() -> FakeEmbedder:
    return FakeEmbedder()


@pytest.fixture
def api(
    settings: Settings, make_client: Callable[[Settings], TestClient],
    embedder: FakeEmbedder,
) -> TestClient:
    client = make_client(settings)
    client.app.dependency_overrides[get_embedder] = lambda: embedder
    return client


def indexed(api: TestClient, files: dict[str, str]) -> str:
    base = prepared(api, files)
    response = api.post(f"{base}/index")
    assert response.status_code == 200, response.text
    return base


def search(api: TestClient, base: str, query: str, **options) -> dict:
    response = api.post(f"{base}/search", json={"query": query, **options})
    assert response.status_code == 200, response.text
    return response.json()


def symbols(result: dict) -> set[str]:
    return {f"{h['chunk']['path'].split('/')[-1]}:{h['chunk']['symbol']}"
            for h in result["hits"]}


def test_login_question_reaches_the_database(api: TestClient) -> None:
    base = indexed(api, demo_files())

    result = search(api, base, QUESTION, mode="graph", limit=10)

    assert {"LoginForm.tsx:LoginForm.handleLogin", "api.ts:login", "main.py:login",
            "auth_service.py:authenticate", "database.py:find_user"} <= symbols(result)
    by_name = {h["chunk"]["symbol"]: h for h in result["hits"]}
    # A direct name match claims no relationship.
    assert by_name["LoginForm.handleLogin"]["path_status"] is None
    statuses = {h["path_status"] for h in result["hits"]}
    assert "VERIFIED" in statuses and "UNRESOLVED" not in statuses
    assert "VERIFIED" in by_name["find_user"]["reasons"][0]
    kinds = {r["type"] for r in result["relationships"]}
    assert {"CALLS", "CALLS_API", "CONNECTS_TO_DATABASE"} <= kinds
    assert {r["status"] for r in result["relationships"]
            if r["type"] == "CALLS_API"} == {"INFERRED"}


def test_path_status_never_improves_after_an_inferred_link(api: TestClient) -> None:
    files = {
        "s/main.py": "from fastapi import FastAPI\nfrom db import save\napp = FastAPI()\n"
                     "@app.post('/api/pay')\ndef zzz():\n    save()\n",
        "s/db.py": "def save():\n    pass\n",
        "s/web.js": "function checkout() { fetch('/api/pay', {method: 'POST'}); }\n",
    }
    base = indexed(api, files)

    result = search(api, base, "checkout", mode="graph")

    status = {h["chunk"]["symbol"]: h["path_status"] for h in result["hits"]
              if h["chunk"]["symbol"]}
    assert status == {"checkout": None, "zzz": "INFERRED", "save": "INFERRED"}


def test_every_mode_returns_located_code(api: TestClient) -> None:
    base = indexed(api, demo_files())

    for mode in ("semantic", "keyword", "graph", "hybrid"):
        result = search(api, base, "authenticate the login password", mode=mode, limit=5)
        assert 0 < len(result["hits"]) <= 5, mode
        for hit in result["hits"]:
            assert hit["chunk"]["start_line"] <= hit["chunk"]["end_line"]
            assert hit["found_by"] and hit["reasons"]
    hybrid = search(api, base, QUESTION)
    assert any(len(hit["found_by"]) > 1 for hit in hybrid["hits"])


def test_unmatched_question_says_the_graph_added_nothing(api: TestClient) -> None:
    base = indexed(api, demo_files())

    result = search(api, base, "zebra giraffe", mode="graph")

    assert result["hits"] == [] and result["warnings"]
    assert search(api, base, "zebra giraffe", mode="keyword")["hits"] == []


def test_secrets_never_reach_the_index(api: TestClient, settings: Settings) -> None:
    files = {"a.py": "def connect():\n    password = 'very-secret-value'\n    return 1\n",
             ".env": "TOKEN=another-secret\n"}
    base = indexed(api, files)

    result = search(api, base, "connect password token", mode="keyword")

    assert "very-secret-value" not in str(result)
    project = settings.storage_dir / "projects" / base.rsplit("/", 1)[1]
    stored = (project / "chunks.json").read_text("utf-8")
    assert "very-secret-value" not in stored and "another-secret" not in stored


def test_order_of_steps_and_clear_errors(api: TestClient, embedder: FakeEmbedder) -> None:
    base = f"/api/projects/{upload(api, demo_files())}"
    assert api.post(f"{base}/index").status_code == 404  # not analysed yet
    api.post(f"{base}/analyze")
    assert api.post(f"{base}/index").status_code == 404  # no graph yet
    api.post(f"{base}/graph/build")
    assert api.get(f"{base}/index").json() == {
        "indexed": False, "current": False, "manifest": None}
    assert api.post(f"{base}/search", json={"query": "x"}).status_code == 404

    assert api.post(f"{base}/index").json()["chunk_count"] > 5
    assert api.get(f"{base}/index").json()["current"] is True

    api.post(f"{base}/graph/build")  # the graph changed
    assert api.get(f"{base}/index").json()["current"] is False
    assert api.post(f"{base}/search", json={"query": "x"}).status_code == 409
    assert api.post(f"{base}/index").status_code == 200
    embedder.name = "another-model"
    assert api.post(f"{base}/search", json={"query": "x"}).status_code == 409


def test_failed_reindex_keeps_the_old_index(
    api: TestClient, embedder: FakeEmbedder, settings: Settings
) -> None:
    base = indexed(api, demo_files())
    settings.embedding_cache_file.unlink()  # otherwise nothing is embedded again
    embedder.fail = True
    with pytest.raises(RuntimeError):
        api.post(f"{base}/index")
    embedder.fail = False

    assert search(api, base, "login", mode="semantic")["hits"]


def test_request_validation_and_origin(api: TestClient) -> None:
    base = indexed(api, demo_files())

    for body in ({"query": ""}, {"query": "x" * 1001}, {"query": "x", "limit": 0},
                 {"query": "x", "mode": "magic"}):
        assert api.post(f"{base}/search", json=body).status_code == 422
    blocked = api.post(f"{base}/search", json={"query": "x"},
                       headers={"Origin": "https://evil.example"})
    assert blocked.status_code == 403


def test_projects_are_isolated_and_deletion_removes_vectors(
    api: TestClient, settings: Settings
) -> None:
    first = indexed(api, {"a.py": "def alpha():\n    pass\n"})
    second = indexed(api, {"b.py": "def beta():\n    pass\n"})
    assert symbols(search(api, first, "beta alpha", mode="semantic")) == {"a.py:alpha"}

    assert api.delete(first).status_code == 204

    names = {c.name for c in VectorStore(settings.vector_dir)._client().list_collections()}
    assert names == {f"project_{second.rsplit('/', 1)[1]}"}


def test_lost_vectors_ask_for_a_new_index(
    api: TestClient, settings: Settings
) -> None:
    base = indexed(api, demo_files())
    assert search(api, base, "login")["hits"]
    VectorStore(settings.vector_dir).delete(base.rsplit("/", 1)[1])

    assert api.post(f"{base}/search", json={"query": "login"}).status_code == 404
    api.post(f"{base}/analyze")  # removes the graph
    assert api.post(f"{base}/search", json={"query": "login"}).status_code == 404
    assert api.get(f"{base}/index").json()["current"] is False


def test_missing_model_gives_instructions(
    settings: Settings, make_client: Callable[[Settings], TestClient]
) -> None:
    client = make_client(settings)
    base = prepared(client, demo_files())

    assert client.get("/api/rag/model").json()["ready"] is False
    response = client.post(f"{base}/index")
    assert response.status_code == 503
    assert "app.rag.download_model" in response.json()["detail"]
    assert client.delete(base).status_code == 204


class CountingEmbedder(FakeEmbedder):
    def __init__(self) -> None:
        super().__init__()
        self.encoded = 0

    def encode(self, texts: list[str]) -> list[list[float]]:
        self.encoded += len(texts)
        return super().encode(texts)


def test_a_new_version_only_embeds_what_changed(
    api: TestClient, settings: Settings,
) -> None:
    counting = CountingEmbedder()
    api.app.dependency_overrides[get_embedder] = lambda: counting
    files = {"app/a.py": "def alpha():\n    return 1\n",
             "app/b.py": "def beta():\n    return 2\n"}

    first_base = prepared(api, files)
    first = api.post(f"{first_base}/index").json()
    assert (first["reused_chunks"], first["embedded_chunks"]) == (0, first["chunk_count"])

    again = api.post(f"{first_base}/index").json()
    assert (again["embedded_chunks"], counting.encoded) == (0, first["chunk_count"])

    changed = {**files, "app/b.py": "def beta():\n    return 3\n"}
    base = prepared(api, changed)
    second = api.post(f"{base}/index").json()
    assert second["reused_chunks"] >= 1
    assert 1 <= second["embedded_chunks"] < second["chunk_count"]
    assert counting.encoded == first["chunk_count"] + second["embedded_chunks"]
    found = search(api, base, "alpha", mode="semantic")
    assert found["hits"][0]["chunk"]["symbol"] == "alpha"


def test_deleting_a_project_removes_its_cached_vectors(
    api: TestClient, settings: Settings,
) -> None:
    base = indexed(api, {"a.py": "def alpha():\n    return 1\n"})

    assert api.delete(base).status_code == 204

    with sqlite3.connect(settings.embedding_cache_file) as connection:
        assert connection.execute("SELECT COUNT(*) FROM vectors").fetchone() == (0,)


def test_a_damaged_cache_does_not_stop_indexing(
    api: TestClient, settings: Settings,
) -> None:
    base = prepared(api, {"a.py": "def alpha():\n    return 1\n"})
    settings.embedding_cache_file.parent.mkdir(parents=True, exist_ok=True)
    settings.embedding_cache_file.write_bytes(b"not a database" * 200)

    response = api.post(f"{base}/index")

    assert response.status_code == 200
    assert any("cache" in w for w in response.json()["warnings"])
    assert response.json()["embedded_chunks"] == response.json()["chunk_count"]
