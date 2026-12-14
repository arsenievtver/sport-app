from fastapi.testclient import TestClient

from app.api.v1.mcp_guided import token_matches
from app.core.config import settings
from app.main import app


def test_token_matches() -> None:
    assert token_matches("secret", "secret") is True
    assert token_matches("secret", "secreT") is False
    assert token_matches("a", "ab") is False


def test_mcp_athletes_requires_token(monkeypatch) -> None:
    monkeypatch.setattr(settings, "guided_workout_mcp_token", "secret-token")
    client = TestClient(app)
    assert client.get("/api/v1/mcp/athletes").status_code == 401
    bad = client.get(
        "/api/v1/mcp/athletes",
        headers={"Authorization": "Bearer other-token"},
    )
    assert bad.status_code == 401


def test_mcp_athletes_unavailable_without_server_token(monkeypatch) -> None:
    monkeypatch.setattr(settings, "guided_workout_mcp_token", None)
    client = TestClient(app)
    response = client.get(
        "/api/v1/mcp/athletes",
        headers={"Authorization": "Bearer secret-token"},
    )
    assert response.status_code == 503
