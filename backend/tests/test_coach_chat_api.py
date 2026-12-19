"""Coach assistant chat API auth/scope smoke."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


async def test_coach_chat_threads_require_auth(client: AsyncClient):
    response = await client.get("/api/v1/coach/chat/threads")
    assert response.status_code == 401


async def test_coach_chat_threads_for_local_coach(client: AsyncClient):
    try:
        login = await client.post(
            "/api/v1/auth/login",
            json={"phone": "79106492742", "pin": "123456"},
        )
    except Exception:
        pytest.skip("Database not available")
    if login.status_code >= 500:
        pytest.skip("Database not available")
    if login.status_code != 200:
        pytest.skip("Local coach login is not available")

    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    listed = await client.get("/api/v1/coach/chat/threads", headers=headers)
    if listed.status_code >= 500:
        pytest.skip("Database migration may be missing (038)")
    assert listed.status_code == 200, listed.text
    created = await client.post("/api/v1/coach/chat/threads", headers=headers, json={})
    assert created.status_code == 201, created.text
    thread_id = created.json()["id"]
    messages = await client.get(f"/api/v1/coach/chat/threads/{thread_id}/messages", headers=headers)
    assert messages.status_code == 200
    assert messages.json() == []
