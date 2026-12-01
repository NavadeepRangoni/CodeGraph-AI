"""Tests for the health endpoint and host protection."""

import platform
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app


@pytest.fixture
def client() -> TestClient:
    # TestClient calls the app in memory; no server or network port is needed.
    return TestClient(app, base_url="http://127.0.0.1")


def test_health_returns_ok(client: TestClient) -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["app_name"] == "CodeGraph AI"
    assert body["version"] == "0.9.0"
    assert body["python_version"] == platform.python_version()
    # The timestamp must be timezone-aware.
    parsed = datetime.fromisoformat(body["timestamp"].replace("Z", "+00:00"))
    assert parsed.tzinfo is not None


def test_health_uses_injected_settings(client: TestClient) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(app_name="Test App")
    try:
        assert client.get("/api/health").json()["app_name"] == "Test App"
    finally:
        app.dependency_overrides.clear()


def test_unknown_host_is_rejected(client: TestClient) -> None:
    response = client.get("/api/health", headers={"host": "evil.example.com"})

    assert response.status_code == 400


def test_unknown_route_returns_404(client: TestClient) -> None:
    assert client.get("/api/missing").status_code == 404
