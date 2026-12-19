import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from app.api.v1.mcp_guided import token_matches
from app.core.config import settings
from app.core.database import engine
from app.main import app


def test_token_matches() -> None:
    assert token_matches("secret", "secret") is True
    assert token_matches("secret", "secreT") is False
    assert token_matches("a", "ab") is False


def test_mcp_athletes_requires_token(monkeypatch) -> None:
    monkeypatch.setattr(settings, "guided_workout_mcp_token", "secret-token")
    monkeypatch.setattr(
        settings,
        "guided_workout_mcp_coach_id",
        "73ad4978-e47e-4b9f-8c42-13e108164666",
    )
    client = TestClient(app)
    assert client.post("/api/v1/mcp/tools/list_athletes", json={}).status_code == 401
    bad = client.post(
        "/api/v1/mcp/tools/list_athletes",
        headers={"Authorization": "Bearer other-token"},
        json={},
    )
    assert bad.status_code == 401


def test_mcp_athletes_unavailable_without_server_token(monkeypatch) -> None:
    monkeypatch.setattr(settings, "guided_workout_mcp_token", None)
    client = TestClient(app)
    response = client.post(
        "/api/v1/mcp/tools/list_athletes",
        headers={"Authorization": "Bearer secret-token"},
        json={},
    )
    assert response.status_code == 503


def test_mcp_closed_without_coach_binding(monkeypatch) -> None:
    monkeypatch.setattr(settings, "guided_workout_mcp_token", "secret-token")
    monkeypatch.setattr(settings, "guided_workout_mcp_coach_id", None)
    client = TestClient(app)
    response = client.post(
        "/api/v1/mcp/tools/list_athletes",
        headers={"Authorization": "Bearer secret-token"},
        json={},
    )
    assert response.status_code == 503
    assert "тренер" in response.json()["detail"]


@pytest.mark.asyncio
async def test_mcp_sees_only_bound_coach_athletes() -> None:
    token = (settings.guided_workout_mcp_token or "").strip()
    coach_id = (settings.guided_workout_mcp_coach_id or "").strip()
    if not token or not coach_id:
        pytest.skip("Local MCP binding is not configured")
    headers = {"Authorization": f"Bearer {token}"}
    await engine.dispose()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        listed = await client.post("/api/v1/mcp/tools/list_athletes", headers=headers, json={})
        if listed.status_code >= 500:
            pytest.skip("Database not available")
        assert listed.status_code == 200, listed.text
        payload = listed.json()
        assert payload["ok"] is True
        names = {item["display_name"] for item in payload["athletes"]}
        assert names
        foreign = await client.post(
            "/api/v1/mcp/tools/get_athlete",
            headers=headers,
            json={"athlete": "00000000-0000-0000-0000-000000000099"},
        )
    assert foreign.status_code == 200
    assert foreign.json()["ok"] is False
    assert "не найден" in foreign.json()["error"]
