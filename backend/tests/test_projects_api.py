from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from tests.conftest import build_zip

SAMPLE = {
    "api/main.py": "from fastapi import FastAPI\napp = FastAPI()\n",
    "requirements.txt": "fastapi\n",
    ".env": "SECRET=1\n",
}


def upload(client: TestClient, data: bytes, filename: str = "demo.zip", **kwargs):
    return client.post(
        "/api/projects/upload",
        files={"file": (filename, data, "application/zip")},
        **kwargs,
    )


def leftovers(settings: Settings) -> list[str]:
    folder = settings.storage_dir / "projects"
    return [p.name for p in folder.iterdir()] if folder.exists() else []


def test_full_zip_lifecycle(api: TestClient, settings: Settings) -> None:
    created = upload(api, build_zip(SAMPLE))
    assert created.status_code == 201
    body = created.json()
    assert body["name"] == "demo"
    assert body["file_count"] == 2
    assert body["languages"] == {"Python": 1}
    assert body["frameworks"][0]["name"] == "FastAPI"
    assert body["skipped"]["items"] == [{"path": ".env", "reason": "secret_file"}]
    project_id = body["id"]
    assert not (settings.storage_dir / "projects" / project_id / "files" / ".env").exists()

    assert [p["id"] for p in api.get("/api/projects").json()] == [project_id]
    assert api.get(f"/api/projects/{project_id}").json() == body
    tree = api.get(f"/api/projects/{project_id}/tree").json()
    assert [c["name"] for c in tree["children"]] == ["api", "requirements.txt"]

    assert api.delete(f"/api/projects/{project_id}").status_code == 204
    assert api.get(f"/api/projects/{project_id}").status_code == 404
    assert leftovers(settings) == []


@pytest.mark.parametrize(
    "data, filename",
    [(b"garbage", "a.zip"), (build_zip({"../x.py": "1"}), "a.zip"),
     (build_zip({".env": "A=1"}), "a.zip"), (build_zip({}), "a.zip"),
     (b"text", "a.txt")],
)
def test_bad_uploads_leave_nothing_behind(
    api: TestClient, settings: Settings, data: bytes, filename: str
) -> None:
    response = upload(api, data, filename)

    assert response.status_code == 400
    assert response.json()["detail"]
    assert leftovers(settings) == []


@pytest.mark.parametrize("project_id", ["nope", "0" * 32, "..", "%2e%2e"])
def test_unknown_project(api: TestClient, project_id: str) -> None:
    assert api.get(f"/api/projects/{project_id}/tree").status_code == 404


def test_folder_upload(api: TestClient) -> None:
    response = api.post(
        "/api/projects/folder",
        data={"name": "picked", "paths": ["shop/main.py", "shop/.env"]},
        files=[("files", ("main.py", b"x = 1")), ("files", (".env", b"A=1"))],
    )

    assert response.status_code == 201
    assert response.json()["source"] == "folder"
    assert [f["path"] for f in response.json()["files"]] == ["shop/main.py"]


def test_folder_upload_accepts_more_than_1000_files(api: TestClient) -> None:
    count = 1100
    response = api.post(
        "/api/projects/folder",
        data={"paths": [f"f{i}.py" for i in range(count)]},
        files=[("files", (f"f{i}.py", b"x = 1")) for i in range(count)],
    )

    assert response.status_code == 201
    assert response.json()["file_count"] == count


@pytest.mark.parametrize("paths", [["../x.py"], ["a.py", "b.py"]])
def test_folder_upload_rejects_bad_input(
    api: TestClient, settings: Settings, paths: list[str]
) -> None:
    response = api.post(
        "/api/projects/folder",
        data={"paths": paths},
        files=[("files", ("x.py", b"x = 1"))],
    )

    assert response.status_code == 400
    assert leftovers(settings) == []


def test_foreign_origin_cannot_write(api: TestClient) -> None:
    evil = {"origin": "https://evil.example.com"}
    assert upload(api, build_zip(SAMPLE), headers=evil).status_code == 403
    assert api.delete(f"/api/projects/{'0' * 32}", headers=evil).status_code == 403
    allowed = {"origin": "http://127.0.0.1:5173"}
    assert upload(api, build_zip(SAMPLE), headers=allowed).status_code == 201


@pytest.mark.parametrize("path", ["/api/projects/upload", "/api/projects/folder"])
def test_oversized_request_is_refused(
    settings: Settings, make_client: Callable[[Settings], TestClient], path: str
) -> None:
    client = make_client(settings.model_copy(update={"max_upload_bytes": 1000}))
    headers = {"content-type": "multipart/form-data; boundary=x"}

    declared = client.post(path, content=b"a" * 5000, headers=headers)
    # A generator body is sent without Content-Length.
    streamed = client.post(
        path,
        content=(chunk for chunk in [b'--x\r\nContent-Disposition: form-data; '
                                     b'name="file"; filename="a.zip"\r\n\r\n',
                                     b"a" * 5000]),
        headers=headers,
    )

    assert declared.status_code == 413
    assert streamed.status_code == 413
