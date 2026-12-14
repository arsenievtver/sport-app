"""Stdio MCP server. Cursor launches it via scripts/guided-workout-mcp.sh."""

from __future__ import annotations

import json
import logging
import sys
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.mcpserver import MCPServer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory
from app.schemas.guided_workout import GuidedBlock, GuidedWorkoutValidationError
from app.services.guided_workout import GuidedWorkoutService, workout_payload

logger = logging.getLogger(__name__)

INSTRUCTIONS = """
Тренировки атлета с таймером и короткими фразами.
Сначала list_athletes, потом create_guided_workout.
Интервал идёт сам. Силовая ждёт отметку подхода.
Открытый блок идёт, пока атлет не скажет «готово».
Отдых, который тренер не написал, задай явно.
Не выдумывай вес или повторы.
cue — короткая фраза в наушники.
Полный текст клади в source_text и в detail.
""".strip()

CREATE_DESCRIPTION = """
Записать атлету тренировку для плеера.
athlete — id, телефон или часть имени.
Если имя неоднозначно, вернётся список и запись не создастся.
kind=interval: work_sec, затем rest_sec, на каждый раунд в rounds.
У раунда своя cue. midpoint_cue — фраза на середине раунда.
kind=sets: атлет отмечает подход сам.
sets — reps, load_kg, note. rest_sec после каждого подхода.
kind=open: без таймера, пока атлет не нажмёт «готово».
Если тренер не написал отдых: мешок 60, база 120, пресс 60.
""".strip()

mcp = MCPServer(
    "sport-app",
    instructions=INSTRUCTIONS,
    log_level="WARNING",
)


def _json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _blocks(blocks: list[GuidedBlock]) -> list[dict[str, Any]]:
    return [block.model_dump() for block in blocks]


@asynccontextmanager
async def _session() -> AsyncIterator[AsyncSession]:
    async with async_session_factory() as db:
        try:
            yield db
            await db.commit()
        except Exception:
            await db.rollback()
            raise


def _workout_id(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value.strip())
    except ValueError as exc:
        raise GuidedWorkoutValidationError("Некорректный id тренировки") from exc


def _fail(exc: Exception) -> str:
    if isinstance(exc, GuidedWorkoutValidationError):
        return _json({"ok": False, "error": str(exc)})
    logger.exception("guided workout mcp failed")
    return _json({"ok": False, "error": "Не удалось записать тренировку"})


@mcp.tool(
    description="Атлеты: id, имя, телефон. Пустой query — все, иначе id, телефон или часть имени.",
)
async def list_athletes(query: str = "") -> str:
    try:
        async with _session() as db:
            athletes = await GuidedWorkoutService(db).list_athletes(query)
        return _json({"ok": True, "athletes": athletes})
    except Exception as exc:
        return _fail(exc)


@mcp.tool(description=CREATE_DESCRIPTION)
async def create_guided_workout(
    athlete: str,
    title: str,
    blocks: list[GuidedBlock],
    source_text: str = "",
) -> str:
    try:
        async with _session() as db:
            service = GuidedWorkoutService(db)
            profile = await service.resolve_athlete(athlete)
            row = await service.create(profile.id, title, source_text, _blocks(blocks))
            payload = workout_payload(row)
        return _json({"ok": True, "workout": payload})
    except Exception as exc:
        return _fail(exc)


@mcp.tool(description="Тренировки атлета для плеера: id, название и названия блоков.")
async def list_guided_workouts(athlete: str) -> str:
    try:
        async with _session() as db:
            service = GuidedWorkoutService(db)
            profile = await service.resolve_athlete(athlete)
            rows = await service.list_for_athlete(profile.id)
        workouts = [
            {
                "id": str(item.id),
                "title": item.title,
                "blocks": [block.title for block in item.blocks],
                "created_at": item.created_at.isoformat(),
            }
            for item in rows
        ]
        return _json({"ok": True, "athlete_id": str(profile.id), "workouts": workouts})
    except Exception as exc:
        return _fail(exc)


@mcp.tool(description="Полная тренировка по id: блоки, фразы, исходный текст.")
async def get_guided_workout(workout_id: str) -> str:
    try:
        async with _session() as db:
            row = await GuidedWorkoutService(db).get(_workout_id(workout_id))
            payload = workout_payload(row)
        return _json({"ok": True, "workout": payload})
    except Exception as exc:
        return _fail(exc)


@mcp.tool(description="Заменить название, текст и блоки уже записанной тренировки.")
async def replace_guided_workout(
    workout_id: str,
    title: str,
    blocks: list[GuidedBlock],
    source_text: str = "",
) -> str:
    try:
        async with _session() as db:
            row = await GuidedWorkoutService(db).replace(
                _workout_id(workout_id),
                title,
                source_text,
                _blocks(blocks),
            )
            payload = workout_payload(row)
        return _json({"ok": True, "workout": payload})
    except Exception as exc:
        return _fail(exc)


@mcp.tool(description="Удалить тренировку плеера по id.")
async def delete_guided_workout(workout_id: str) -> str:
    try:
        async with _session() as db:
            await GuidedWorkoutService(db).delete(_workout_id(workout_id))
        return _json({"ok": True, "deleted": workout_id})
    except Exception as exc:
        return _fail(exc)


def main() -> None:
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
