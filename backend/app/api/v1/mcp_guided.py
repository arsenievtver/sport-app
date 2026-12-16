"""Guided workouts for the Cursor MCP. Bearer token, not a user session."""

from __future__ import annotations

import secrets
from datetime import date, time
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import bearer_scheme
from app.models.activity_type import ActivityType
from app.models.enums import CoachAthleteLinkStatus
from app.models.user import CoachAthleteLink
from app.schemas.guided_workout import GuidedBlock, GuidedWorkoutValidationError
from app.services.guided_workout import GuidedWorkoutService, workout_payload
from app.services.schedule import ScheduleService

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


class McpGuidedWorkoutWrite(BaseModel):
    athlete: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=200)
    source_text: str = ""
    blocks: list[GuidedBlock] = Field(min_length=1, max_length=40)
    activity: str = ""


class McpAttachActivity(BaseModel):
    activity: str = Field(min_length=1, max_length=200)


class McpSlotActivity(BaseModel):
    athlete: str = Field(min_length=1, max_length=200)
    day_of_week: int = Field(ge=0, le=6)
    start_time: str = Field(min_length=4, max_length=5)
    activity_id: UUID


class McpCompleteSlot(BaseModel):
    athlete: str = Field(min_length=1, max_length=200)
    occurrence_date: str = Field(min_length=10, max_length=10)
    start_time: str = Field(min_length=4, max_length=5)
    activity_id: UUID
    effort: int = Field(default=5, ge=1, le=10)


class McpSlotEffort(BaseModel):
    athlete: str = Field(min_length=1, max_length=200)
    occurrence_date: str = Field(min_length=10, max_length=10)
    start_time: str = Field(min_length=4, max_length=5)
    effort: int = Field(ge=1, le=10)


class McpGuidedWorkoutReplace(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    source_text: str = ""
    blocks: list[GuidedBlock] = Field(min_length=1, max_length=40)


def _validation_error(exc: GuidedWorkoutValidationError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


@router.get("/athletes", dependencies=[Depends(require_mcp_token)])
async def list_athletes(
    db: Annotated[AsyncSession, Depends(get_db)],
    query: str = "",
) -> dict[str, Any]:
    athletes = await GuidedWorkoutService(db).list_athletes(query)
    return {"ok": True, "athletes": athletes}


@router.get("/guided-workouts", dependencies=[Depends(require_mcp_token)])
async def list_guided_workouts(
    db: Annotated[AsyncSession, Depends(get_db)],
    athlete: str = Query(min_length=1),
) -> dict[str, Any]:
    service = GuidedWorkoutService(db)
    try:
        profile = await service.resolve_athlete(athlete)
        rows = await service.list_for_athlete(profile.id)
    except GuidedWorkoutValidationError as exc:
        raise _validation_error(exc) from exc
    return {
        "ok": True,
        "athlete_id": str(profile.id),
        "workouts": [
            {
                "id": str(item.id),
                "title": item.title,
                "blocks": [block.title for block in item.blocks],
                "activity_type_id": (
                    str(item.activity_type_id) if item.activity_type_id else None
                ),
                "created_at": item.created_at.isoformat(),
            }
            for item in rows
        ],
    }


@router.post("/guided-workouts", dependencies=[Depends(require_mcp_token)])
async def create_guided_workout(
    data: McpGuidedWorkoutWrite,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    service = GuidedWorkoutService(db)
    try:
        profile = await service.resolve_athlete(data.athlete)
        row = await service.create(profile.id, data.title, data.source_text, data.blocks)
        activity_name = None
        if data.activity.strip():
            activity_name = await service.attach_to_schedule_activity(row, data.activity)
    except GuidedWorkoutValidationError as exc:
        raise _validation_error(exc) from exc
    payload = workout_payload(row)
    if activity_name:
        payload["activity_name"] = activity_name
    return {"ok": True, "workout": payload}


@router.get("/guided-workouts/{workout_id}", dependencies=[Depends(require_mcp_token)])
async def get_guided_workout(
    workout_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    service = GuidedWorkoutService(db)
    try:
        row = await service.get(workout_id)
    except GuidedWorkoutValidationError as exc:
        raise _validation_error(exc) from exc
    return {"ok": True, "workout": workout_payload(row)}


@router.put("/guided-workouts/{workout_id}", dependencies=[Depends(require_mcp_token)])
async def replace_guided_workout(
    workout_id: UUID,
    data: McpGuidedWorkoutReplace,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    service = GuidedWorkoutService(db)
    try:
        row = await service.replace(workout_id, data.title, data.source_text, data.blocks)
    except GuidedWorkoutValidationError as exc:
        raise _validation_error(exc) from exc
    return {"ok": True, "workout": workout_payload(row)}


@router.post(
    "/guided-workouts/{workout_id}/activity",
    dependencies=[Depends(require_mcp_token)],
)
async def attach_guided_workout(
    workout_id: UUID,
    data: McpAttachActivity,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    service = GuidedWorkoutService(db)
    try:
        row = await service.get(workout_id)
        activity_name = await service.attach_to_schedule_activity(row, data.activity)
    except GuidedWorkoutValidationError as exc:
        raise _validation_error(exc) from exc
    payload = workout_payload(row)
    payload["activity_name"] = activity_name
    return {"ok": True, "workout": payload}


@router.get("/schedule", dependencies=[Depends(require_mcp_token)])
async def list_schedule(
    db: Annotated[AsyncSession, Depends(get_db)],
    athlete: str = Query(min_length=1),
    days: int = Query(default=14, ge=1, le=56),
) -> dict[str, Any]:
    service = GuidedWorkoutService(db)
    try:
        profile = await service.resolve_athlete(athlete)
    except GuidedWorkoutValidationError as exc:
        raise _validation_error(exc) from exc
    sessions = await ScheduleService(db).list_upcoming_for_athlete(profile, days=days)
    return {
        "ok": True,
        "athlete_id": str(profile.id),
        "sessions": [session.model_dump(mode="json") for session in sessions],
    }


def _clock(value: str) -> time:
    parts = value.strip().split(":")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Время в формате ЧЧ:ММ")
    hour, minute = int(parts[0]), int(parts[1])
    if hour > 23 or minute > 59:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Время в формате ЧЧ:ММ")
    return time(hour, minute)


def _contains(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@router.get("/activities", dependencies=[Depends(require_mcp_token)])
async def search_activities(
    db: Annotated[AsyncSession, Depends(get_db)],
    query: str = "",
    athlete: str = "",
) -> dict[str, Any]:
    coach_ids: list[UUID] = []
    if athlete.strip():
        try:
            profile = await GuidedWorkoutService(db).resolve_athlete(athlete)
        except GuidedWorkoutValidationError as exc:
            raise _validation_error(exc) from exc
        coach_rows = await db.execute(
            select(CoachAthleteLink.coach_id).where(
                CoachAthleteLink.athlete_id == profile.id,
                CoachAthleteLink.status == CoachAthleteLinkStatus.active,
            )
        )
        coach_ids = list(coach_rows.scalars().all())
    stmt = (
        select(ActivityType.id, ActivityType.name_ru, ActivityType.met_value)
        .where(ActivityType.is_active.is_(True))
        .order_by(ActivityType.name_ru)
        .limit(20)
    )
    if coach_ids:
        stmt = stmt.where(
            or_(ActivityType.owner_coach_id.is_(None), ActivityType.owner_coach_id.in_(coach_ids))
        )
    else:
        stmt = stmt.where(ActivityType.owner_coach_id.is_(None))
    cleaned = query.strip()
    if cleaned:
        stmt = stmt.where(ActivityType.name_ru.ilike(_contains(cleaned), escape="\\"))
    rows = (await db.execute(stmt)).all()
    return {
        "ok": True,
        "activities": [
            {"id": str(row.id), "name": row.name_ru, "met_value": row.met_value} for row in rows
        ],
    }


@router.post("/schedule/activity", dependencies=[Depends(require_mcp_token)])
async def assign_schedule_activity(
    data: McpSlotActivity,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    service = GuidedWorkoutService(db)
    try:
        profile = await service.resolve_athlete(data.athlete)
    except GuidedWorkoutValidationError as exc:
        raise _validation_error(exc) from exc
    name = await ScheduleService(db).set_athlete_slot_activity(
        profile,
        data.day_of_week,
        _clock(data.start_time),
        data.activity_id,
    )
    return {
        "ok": True,
        "activity_name": name,
        "day_of_week": data.day_of_week,
        "start_time": data.start_time,
    }


@router.post("/schedule/complete-slot", dependencies=[Depends(require_mcp_token)])
async def complete_schedule_slot(
    data: McpCompleteSlot,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    service = GuidedWorkoutService(db)
    try:
        profile = await service.resolve_athlete(data.athlete)
        day = date.fromisoformat(data.occurrence_date)
    except GuidedWorkoutValidationError as exc:
        raise _validation_error(exc) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Дата в формате ГГГГ-ММ-ДД",
        ) from exc
    result = await ScheduleService(db).complete_own_schedule_slot(
        profile,
        day,
        data.start_time,
        data.activity_id,
        data.effort,
    )
    return {
        "ok": True,
        "athlete_id": str(result.athlete_id),
        "occurrence_date": result.occurrence_date.isoformat(),
        "start_time": result.start_time,
        "activity_name": result.activity_name,
        "effort": result.effort,
        "sessions_balance": result.sessions_balance,
    }


@router.post("/schedule/slot-effort", dependencies=[Depends(require_mcp_token)])
async def update_schedule_slot_effort(
    data: McpSlotEffort,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    service = GuidedWorkoutService(db)
    try:
        profile = await service.resolve_athlete(data.athlete)
        day = date.fromisoformat(data.occurrence_date)
    except GuidedWorkoutValidationError as exc:
        raise _validation_error(exc) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Дата в формате ГГГГ-ММ-ДД",
        ) from exc
    result = await ScheduleService(db).update_own_slot_effort(
        profile,
        day,
        data.start_time,
        data.effort,
    )
    return {
        "ok": True,
        "athlete_id": str(result.athlete_id),
        "occurrence_date": result.occurrence_date.isoformat(),
        "start_time": result.start_time,
        "activity_name": result.activity_name,
        "effort": result.effort,
        "sessions_balance": result.sessions_balance,
    }


@router.delete("/guided-workouts/{workout_id}", dependencies=[Depends(require_mcp_token)])
async def delete_guided_workout(
    workout_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    service = GuidedWorkoutService(db)
    try:
        await service.delete(workout_id)
    except GuidedWorkoutValidationError as exc:
        raise _validation_error(exc) from exc
    return {"ok": True, "deleted": str(workout_id)}
