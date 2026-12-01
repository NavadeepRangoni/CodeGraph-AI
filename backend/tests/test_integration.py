"""The whole workflow over real HTTP, plus serving the built frontend.

The server, graph, ChromaDB and Sentence Transformers are real. The embedding
model is tiny and untrained, and Ollama is a local stand-in.
"""

import importlib.util
import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from app.config import PROJECT_ROOT, Settings
from app.main import create_app
from tests.test_rag_model import tiny_model, use_published_layout

SCRIPT = PROJECT_ROOT / "scripts" / "smoke_test.py"


def smoke_module():
    spec = importlib.util.spec_from_file_location("smoke_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def _send(self, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self._send({"models": [{"name": "qwen2.5-coder:1.5b"}]})

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        self._send({"message": {"content": "Simulated answer [R1]."}})


@pytest.fixture
def ollama() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def live(tmp_path: Path, ollama: str) -> Iterator[tuple[str, Settings]]:
    """A real server on a free port."""
    settings = Settings(storage_dir=tmp_path / "storage", ollama_url=ollama,
                        frontend_dir=tmp_path / "none")
    settings.embedding_model_dir.parent.mkdir(parents=True)
    built = tmp_path / "model"
    tiny_model(built)
    use_published_layout(built)
    built.rename(settings.embedding_model_dir)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(create_app(settings), log_level="warning"))
    thread = threading.Thread(
        target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started
    yield f"http://127.0.0.1:{listener.getsockname()[1]}", settings
    server.should_exit = True
    thread.join(timeout=30)
    listener.close()


def test_complete_workflow(live: tuple[str, Settings]) -> None:
    url, settings = live
    smoke = smoke_module()

    with httpx.Client(base_url=url, timeout=120, trust_env=False) as client:
        run = smoke.run_all(client, smoke.sample_zip(), "samples.zip", True, False)
        left = client.get("/api/projects").json()

    report = "\n".join(run.lines)
    assert run.failures == 0, report
    assert "Simulated answer [R1]." in report and "grounding: cited" in report
    assert "PASS  delete project" in report and left == []


def test_smoke_test_reports_an_unreachable_backend() -> None:
    smoke = smoke_module()
    with httpx.Client(base_url="http://127.0.0.1:1", trust_env=False) as client:
        run = smoke.run_all(client, b"", "a.zip", False, False)

    assert run.failures == 1 and "could not talk to the backend" in run.lines[0]


def test_system_status_explains_what_is_missing(
    settings: Settings, make_client: Callable[[Settings], TestClient]
) -> None:
    client = make_client(settings.model_copy(update={"ollama_url": "http://127.0.0.1:1"}))

    body = client.get("/api/system/status").json()

    checks = {c["name"]: c for c in body["checks"]}
    assert body["ready"] is False
    assert "download_model" in checks["Embedding model"]["detail"]
    assert "not running" in checks["Language model"]["detail"]
    assert "GB free" in checks["Disk space"]["detail"]


def test_built_frontend_is_served_safely(
    tmp_path: Path, make_client: Callable[[Settings], TestClient]
) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<title>app</title>", encoding="utf-8")
    (dist / "assets" / "a.js").write_text("1", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("no", encoding="utf-8")
    client = make_client(Settings(storage_dir=tmp_path / "s", frontend_dir=dist))

    page = client.get("/")
    assert page.text == "<title>app</title>"
    assert "default-src 'self'" in page.headers["content-security-policy"]
    assert page.headers["cache-control"] == "no-cache"
    assert client.get("/assets/a.js").headers["content-type"].startswith("text/javascript")
    # The API still answers, and nothing outside the folder can be read.
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/projects/unknown").status_code == 404
    for path in ("/%2e%2e/secret.txt", "/..%2fsecret.txt", "/assets/..%5c..%5csecret.txt"):
        assert client.get(path).status_code == 404
    assert client.get("/docs").status_code == 200
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 400


def test_without_a_build_only_the_api_is_served(
    tmp_path: Path, make_client: Callable[[Settings], TestClient]
) -> None:
    client = make_client(
        Settings(storage_dir=tmp_path / "s", frontend_dir=tmp_path / "absent"))

    assert client.get("/").status_code == 404
    assert client.get("/api/health").status_code == 200
