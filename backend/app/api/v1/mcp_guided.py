"""MCP routes for one bound coach. Bearer token, not a user session."""

from __future__ import annotations

import secrets
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import bearer_scheme
from app.models.user import CoachProfile
from app.services.coach_assistant_tools import CoachAssistantTools

router = APIRouter(prefix="/mcp")


def token_matches(presented: str, expected: str) -> bool:
    left = presented.encode()
    right = expected.encode()
    if len(left) != len(right):
        return False
    return secrets.compare_digest(left, right)


async def require_mcp_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> None:
    expected = (settings.guided_workout_mcp_token or "").strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MCP-токен на сервере не задан",
        )
    presented = ""
    if credentials is not None and credentials.scheme.lower() == "bearer":
        presented = credentials.credentials.strip()
    if not token_matches(presented, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный MCP-токен",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def require_mcp_coach(
    _: Annotated[None, Depends(require_mcp_token)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> CoachProfile:
    raw = (settings.guided_workout_mcp_coach_id or "").strip()
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MCP не привязан к тренеру",
        )
    try:
        coach_id = UUID(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MCP не привязан к тренеру",
        ) from exc
    coach = await db.get(CoachProfile, coach_id)
    if coach is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MCP не привязан к тренеру",
        )
    return coach


@router.get("/tools", dependencies=[Depends(require_mcp_token)])
async def list_mcp_tools(
    coach: Annotated[CoachProfile, Depends(require_mcp_coach)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    tools = CoachAssistantTools(db, coach)
    return {
        "ok": True,
        "coach_id": str(coach.id),
        "tools": [
            {"name": spec.name, "description": spec.description, "parameters": spec.parameters}
            for spec in tools.specs()
        ],
    }


@router.post("/tools/{name}")
async def call_mcp_tool(
    name: str,
    body: dict[str, Any],
    coach: Annotated[CoachProfile, Depends(require_mcp_coach)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    return await CoachAssistantTools(db, coach).call(name, body)
