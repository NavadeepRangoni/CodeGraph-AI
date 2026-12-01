"""Source preview: only stored files, with secrets masked."""

import pytest
from fastapi.testclient import TestClient

from tests.test_analysis_api import upload


def test_preview_returns_masked_content(api: TestClient) -> None:
    source = 'x = 1\r\npassword = "abc123"\r\n'
    base = f"/api/projects/{upload(api, {'app/a.py': source})}"

    body = api.get(f"{base}/file", params={"path": "app/a.py"}).json()

    assert body == {"path": "app/a.py", "language": "Python",
                    "content": 'x = 1\npassword = "[REDACTED]"\n'}


@pytest.mark.parametrize("path", [
    "../project.json", "/etc/passwd", "app/../a.py", "app", "APP/a.py", ".env", ""])
def test_preview_rejects_other_paths(api: TestClient, path: str) -> None:
    project = upload(api, {"app/a.py": "x = 1\n", ".env": "K=v\n"})

    response = api.get(f"/api/projects/{project}/file", params={"path": path})

    assert response.status_code == 404
