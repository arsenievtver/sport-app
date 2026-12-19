from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import normalize_phone
from app.models.guided_workout import AthleteGuidedWorkout
from app.models.user import AthleteProfile, User
from app.schemas.guided_workout import (
    GuidedBlock,
    GuidedWorkoutResponse,
    GuidedWorkoutValidationError,
    normalize_guided_workout,
)
from app.services.schedule import ScheduleService


def _parse_uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def pick_scheduled_activity(query: str, options: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Match a schedule activity by id, exact name, then a unique substring."""
    cleaned = query.strip()
    if not cleaned:
        return []
    folded = cleaned.casefold()
    by_id = [item for item in options if item[0].casefold() == folded]
    if by_id:
        return by_id
    exact = [item for item in options if item[1].casefold() == folded]
    if exact:
        return exact
    return [item for item in options if folded in item[1].casefold()]


def _like_contains(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class GuidedWorkoutService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_athletes(self, query: str = "", limit: int = 50) -> list[dict[str, str | None]]:
        stmt = (
            select(AthleteProfile, User.phone)
            .outerjoin(User, User.id == AthleteProfile.user_id)
            .order_by(AthleteProfile.display_name)
            .limit(limit)
        )
        cleaned = query.strip()
        if cleaned:
            as_uuid = _parse_uuid(cleaned)
            if as_uuid is not None:
                stmt = stmt.where(AthleteProfile.id == as_uuid)
            else:
                phone = _phone_or_none(cleaned)
                if phone is not None:
                    stmt = stmt.where(User.phone == phone)
                else:
                    pattern = _like_contains(cleaned)
                    stmt = stmt.where(AthleteProfile.display_name.ilike(pattern, escape="\\"))
        rows = (await self.db.execute(stmt)).all()
        return [
            {"id": str(profile.id), "display_name": profile.display_name, "phone": phone}
            for profile, phone in rows
        ]

    async def resolve_athlete(self, query: str) -> AthleteProfile:
        cleaned = query.strip()
        if not cleaned:
            raise GuidedWorkoutValidationError("Укажите атлета: id, телефон или имя")
        matches = await self.list_athletes(cleaned, limit=8)
        if len(matches) == 1:
            athlete_id = uuid.UUID(str(matches[0]["id"]))
            profile = await self.db.get(AthleteProfile, athlete_id)
            if profile is None:
                raise GuidedWorkoutValidationError("Атлет не найден")
            return profile
        if not matches:
            raise GuidedWorkoutValidationError("Атлет не найден")
        listed = ", ".join(f"{item['display_name']} ({item['id']})" for item in matches)
        raise GuidedWorkoutValidationError(f"Найдено несколько атлетов: {listed}")

    async def list_for_athlete(self, athlete_id: uuid.UUID) -> list[GuidedWorkoutResponse]:
        stmt = (
            select(AthleteGuidedWorkout)
            .where(AthleteGuidedWorkout.athlete_id == athlete_id)
            .order_by(AthleteGuidedWorkout.created_at.desc())
        )
        rows = (await self.db.execute(stmt)).scalars().all()
        return [_to_response(row) for row in rows]

    async def get(self, workout_id: uuid.UUID) -> AthleteGuidedWorkout:
        row = await self.db.get(AthleteGuidedWorkout, workout_id)
        if row is None:
            raise GuidedWorkoutValidationError("Тренировка не найдена")
        return row

    async def create(
        self,
        athlete_id: uuid.UUID,
        title: str,
        source_text: str | None,
        blocks: list[Any],
    ) -> AthleteGuidedWorkout:
        cleaned, text, stored = normalize_guided_workout(title, source_text, blocks)
        row = AthleteGuidedWorkout(
            athlete_id=athlete_id,
            title=cleaned,
            source_text=text,
            blocks=stored,
        )
        self.db.add(row)
        await self.db.flush()
        await self.db.refresh(row)
        return row

    async def replace(
        self,
        workout_id: uuid.UUID,
        title: str,
        source_text: str | None,
        blocks: list[Any],
    ) -> AthleteGuidedWorkout:
        row = await self.get(workout_id)
        cleaned, text, stored = normalize_guided_workout(title, source_text, blocks)
        row.title = cleaned
        row.source_text = text
        row.blocks = stored
        await self.db.flush()
        await self.db.refresh(row)
        return row

    async def delete(self, workout_id: uuid.UUID) -> None:
        row = await self.get(workout_id)
        await self.db.delete(row)
        await self.db.flush()

    async def attach_to_schedule_activity(self, row: AthleteGuidedWorkout, activity: str) -> str:
        profile = await self.db.get(AthleteProfile, row.athlete_id)
        if profile is None:
            raise GuidedWorkoutValidationError("Атлет не найден")
        sessions = await ScheduleService(self.db).list_upcoming_for_athlete(profile, days=56)
        options: list[tuple[str, str]] = []
        seen: set[uuid.UUID] = set()
        for session in sessions:
            if session.activity_type_id is None or not session.activity_name:
                continue
            if session.activity_type_id in seen:
                continue
            seen.add(session.activity_type_id)
            options.append((str(session.activity_type_id), session.activity_name))
        picked = pick_scheduled_activity(activity, options)
        names = ", ".join(name for _, name in options) or "пусто"
        if not picked:
            raise GuidedWorkoutValidationError(
                f"В расписании нет «{activity.strip()}». Сейчас там: {names}"
            )
        if len(picked) != 1:
            listed = ", ".join(f"{name} ({item_id})" for item_id, name in picked)
            raise GuidedWorkoutValidationError(f"Несколько тренировок подходят: {listed}")
        activity_id = uuid.UUID(picked[0][0])
        others = (
            await self.db.execute(
                select(AthleteGuidedWorkout).where(
                    AthleteGuidedWorkout.athlete_id == row.athlete_id,
                    AthleteGuidedWorkout.activity_type_id == activity_id,
                    AthleteGuidedWorkout.id != row.id,
                )
            )
        ).scalars()
        for other in others:
            other.activity_type_id = None
        row.activity_type_id = activity_id
        await self.db.flush()
        return picked[0][1]

    async def attach_activity_id(self, row: AthleteGuidedWorkout, activity_id: uuid.UUID) -> str:
        from app.models.activity_type import ActivityType

        activity = await self.db.get(ActivityType, activity_id)
        if activity is None or not activity.is_active:
            raise GuidedWorkoutValidationError("Вид тренировки не найден")
        others = (
            await self.db.execute(
                select(AthleteGuidedWorkout).where(
                    AthleteGuidedWorkout.athlete_id == row.athlete_id,
                    AthleteGuidedWorkout.activity_type_id == activity_id,
                    AthleteGuidedWorkout.id != row.id,
                )
            )
        ).scalars()
        for other in others:
            other.activity_type_id = None
        row.activity_type_id = activity_id
        await self.db.flush()
        return activity.name_ru


def _phone_or_none(value: str) -> str | None:
    digits = re.sub(r"\D", "", value)
    if len(digits) < 10:
        return None
    try:
        return normalize_phone(value)
    except ValueError:
        return None


def _to_response(row: AthleteGuidedWorkout) -> GuidedWorkoutResponse:
    return GuidedWorkoutResponse(
        id=row.id,
        title=row.title,
        source_text=row.source_text,
        blocks=[GuidedBlock.model_validate(block) for block in row.blocks],
        created_at=row.created_at,
        activity_type_id=row.activity_type_id,
    )


def workout_payload(row: AthleteGuidedWorkout) -> dict[str, Any]:
    response = _to_response(row)
    return response.model_dump(mode="json", exclude_none=True)
