from pathlib import Path

from fastapi.testclient import TestClient

from app.analysis.worker import IsolatedParser
from tests.conftest import build_zip

SAMPLES = Path(__file__).resolve().parents[2] / "sample_projects"
# Crashes the Python 3.10 interpreter inside ast.parse.
# The comment lines stop the upload filter treating the file as minified code.
CRASHING = "#\n" * 200 + "x = " + "-" * 100_000 + "1\n"


def upload(client: TestClient, files: dict[str, str]) -> str:
    response = client.post(
        "/api/projects/upload", files={"file": ("p.zip", build_zip(files, 0))}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def demo_files() -> dict[str, str]:
    return {
        path.relative_to(SAMPLES).as_posix(): path.read_text("utf-8")
        for path in SAMPLES.rglob("*") if path.is_file() and path.name != ".gitkeep"
    }


def test_login_flow_facts_from_sample_projects(api: TestClient) -> None:
    project = upload(api, demo_files())
    assert api.get(f"/api/projects/{project}/analysis").status_code == 404

    summary = api.post(f"/api/projects/{project}/analyze")

    assert summary.status_code == 200
    assert summary.json()["status_counts"] == {"ok": 7}
    assert summary.json()["unsupported"] == {"JSON": 1, "unknown": 1}
    files = {f["path"]: f for f in api.get(f"/api/projects/{project}/analysis").json()["files"]}
    form = files["demo_shop/frontend/src/LoginForm.tsx"]
    assert ["handleLogin"] in [e["handlers"] for e in form["ui_events"]]
    assert files["demo_shop/frontend/src/api.ts"]["requests"][0]["url"] == "/api/login"
    assert files["demo_shop/backend/main.py"]["routes"][0]["path"] == "/api/login"
    assert files["demo_shop/backend/database.py"]["signals"][0]["kind"] == "database"
    assert files["demo_java/src/UserController.java"]["routes"][0]["path"] == "/api/users/{id}"

    one = api.get(
        f"/api/projects/{project}/analysis/file",
        params={"path": "demo_shop/backend/main.py"},
    )
    assert one.json()["language"] == "Python"
    missing = api.get(f"/api/projects/{project}/analysis/file", params={"path": "../x"})
    assert missing.status_code == 404


def test_interpreter_crash_is_contained(api: TestClient) -> None:
    project = upload(api, {"a.py": "x = 1\n", "b.py": CRASHING, "c.py": "def f(): pass\n"})

    response = api.post(f"/api/projects/{project}/analyze")

    assert response.status_code == 200
    files = api.get(f"/api/projects/{project}/analysis").json()["files"]
    assert [f["status"] for f in files] == ["ok", "failed", "ok"]
    assert "crashed" in files[1]["errors"][0]
    assert api.get("/api/health").status_code == 200


def test_slow_file_is_stopped_and_parser_recovers() -> None:
    with IsolatedParser(timeout=0.0) as parser:
        slow = parser.parse("a.py", "Python", "x = 1\n" * 20_000)
        parser.timeout = 30
        fine = parser.parse("b.py", "Python", "x = 1\n")

    assert "too long" in slow.errors[0]
    assert fine.status == "ok"


def test_analyzing_unknown_project(api: TestClient) -> None:
    assert api.post(f"/api/projects/{'0' * 32}/analyze").status_code == 404


def test_foreign_origin_cannot_start_analysis(api: TestClient) -> None:
    response = api.post(
        f"/api/projects/{'0' * 32}/analyze", headers={"origin": "https://evil.example"}
    )

    assert response.status_code == 403
