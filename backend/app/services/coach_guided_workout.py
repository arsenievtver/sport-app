"""Coach-facing guided tapes: only this coach's athletes, assign after a draft."""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity_type import ActivityType
from app.models.enums import CoachAthleteLinkStatus
from app.models.guided_workout import AthleteGuidedWorkout
from app.models.user import AthleteProfile, CoachAthleteLink, CoachProfile
from app.schemas.guided_workout import (
    CoachGuidedScheduleActivity,
    CoachGuidedWorkoutAssignRequest,
    CoachGuidedWorkoutListItem,
    GuidedWorkoutResponse,
    GuidedWorkoutValidationError,
)
from app.services.guided_workout import GuidedWorkoutService, _to_response
from app.services.schedule import ScheduleService

SCHEDULE_DAYS = 56


class CoachGuidedWorkoutService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.guided = GuidedWorkoutService(db)

    async def list_for_coach(self, coach: CoachProfile) -> list[CoachGuidedWorkoutListItem]:
        athlete_ids = await self._athlete_ids(coach)
        if not athlete_ids:
            return []
        rows = (
            await self.db.execute(
                select(AthleteGuidedWorkout, AthleteProfile, ActivityType)
                .join(AthleteProfile, AthleteProfile.id == AthleteGuidedWorkout.athlete_id)
                .outerjoin(ActivityType, ActivityType.id == AthleteGuidedWorkout.activity_type_id)
                .where(AthleteGuidedWorkout.athlete_id.in_(athlete_ids))
                .order_by(AthleteGuidedWorkout.created_at.desc())
            )
        ).all()
        return [
            CoachGuidedWorkoutListItem(
                id=workout.id,
                athlete_id=athlete.id,
                athlete_name=athlete.display_name,
                title=workout.title,
                activity_type_id=workout.activity_type_id,
                activity_name=activity.name_ru if activity is not None else None,
                created_at=workout.created_at,
            )
            for workout, athlete, activity in rows
        ]

    async def schedule_activities(
        self,
        coach: CoachProfile,
        athlete_id: UUID,
    ) -> list[CoachGuidedScheduleActivity]:
        athlete = await self._require_athlete(coach, athlete_id)
        options = await self._upcoming_activities(coach, athlete)
        if not options:
            return []
        tapes = (
            await self.db.execute(
                select(AthleteGuidedWorkout).where(
                    AthleteGuidedWorkout.athlete_id == athlete.id,
                    AthleteGuidedWorkout.activity_type_id.in_([item[0] for item in options]),
                )
            )
        ).scalars()
        by_activity = {row.activity_type_id: row for row in tapes if row.activity_type_id}
        return [
            CoachGuidedScheduleActivity(
                activity_type_id=activity_id,
                activity_name=name,
                guided_workout_id=(
                    by_activity[activity_id].id if activity_id in by_activity else None
                ),
                guided_title=(
                    by_activity[activity_id].title if activity_id in by_activity else None
                ),
            )
            for activity_id, name in options
        ]

    async def assign(
        self,
        coach: CoachProfile,
        data: CoachGuidedWorkoutAssignRequest,
    ) -> GuidedWorkoutResponse:
        athlete = await self._require_athlete(coach, data.athlete_id)
        try:
            blocks = [block.model_dump(mode="json") for block in data.blocks]
            if data.activity_type_id is None:
                row = await self.guided.create(
                    athlete.id, data.title, data.source_text, blocks
                )
                return _to_response(row)

            options = await self._upcoming_activities(coach, athlete)
            names = {activity_id: name for activity_id, name in options}
            if data.activity_type_id not in names:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=(
                        "Этой тренировки нет в расписании атлета на ближайшие 8 недель. "
                        "Сначала поставьте вид в расписании."
                    ),
                )

            existing = await self._tape_for_activity(athlete.id, data.activity_type_id)
            if existing is not None and not data.replace_existing:
                activity_name = names[data.activity_type_id]
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"У «{activity_name}» уже есть лента «{existing.title}». "
                        "Замените её или выберите другую тренировку."
                    ),
                )
            if existing is not None:
                row = await self.guided.replace(
                    existing.id, data.title, data.source_text, blocks
                )
            else:
                row = await self.guided.create(
                    athlete.id, data.title, data.source_text, blocks
                )
            await self.guided.attach_activity_id(row, data.activity_type_id)
        except GuidedWorkoutValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Тренировка собрана не полностью. Соберите её ещё раз из текста.",
            ) from exc
        await self.db.refresh(row)
        return _to_response(row)

    async def delete(self, coach: CoachProfile, workout_id: UUID) -> None:
        try:
            row = await self.guided.get(workout_id)
        except GuidedWorkoutValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Тренировка не найдена.",
            ) from exc
        await self._require_athlete(coach, row.athlete_id)
        await self.guided.delete(workout_id)

    async def _athlete_ids(self, coach: CoachProfile) -> list[UUID]:
        rows = (
            await self.db.execute(
                select(CoachAthleteLink.athlete_id).where(
                    CoachAthleteLink.coach_id == coach.id,
                    CoachAthleteLink.status == CoachAthleteLinkStatus.active,
                )
            )
        ).scalars()
        return list(rows)

    async def _require_athlete(self, coach: CoachProfile, athlete_id: UUID) -> AthleteProfile:
        link = (
            await self.db.execute(
                select(CoachAthleteLink).where(
                    CoachAthleteLink.coach_id == coach.id,
                    CoachAthleteLink.athlete_id == athlete_id,
                    CoachAthleteLink.status == CoachAthleteLinkStatus.active,
                )
            )
        ).scalar_one_or_none()
        if link is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Этот атлет сейчас не в вашем списке.",
            )
        athlete = await self.db.get(AthleteProfile, athlete_id)
        if athlete is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Этот атлет сейчас не в вашем списке.",
            )
        return athlete

    async def _upcoming_activities(
        self,
        coach: CoachProfile,
        athlete: AthleteProfile,
    ) -> list[tuple[UUID, str]]:
        sessions = await ScheduleService(self.db).list_upcoming_for_athlete(
            athlete, days=SCHEDULE_DAYS
        )
        options: list[tuple[UUID, str]] = []
        seen: set[UUID] = set()
        for session in sessions:
            if session.coach_id != coach.id:
                continue
            if session.activity_type_id is None or not session.activity_name:
                continue
            if session.activity_type_id in seen:
                continue
            seen.add(session.activity_type_id)
            options.append((session.activity_type_id, session.activity_name))
        return options

    async def _tape_for_activity(
        self,
        athlete_id: UUID,
        activity_id: UUID,
    ) -> AthleteGuidedWorkout | None:
        return (
            await self.db.execute(
                select(AthleteGuidedWorkout).where(
                    AthleteGuidedWorkout.athlete_id == athlete_id,
                    AthleteGuidedWorkout.activity_type_id == activity_id,
                )
            )
        ).scalar_one_or_none()
