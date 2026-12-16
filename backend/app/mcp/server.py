"""Cursor MCP. Talks to the sport-app API, not to a local database.

SPORT_APP_API_URL defaults to the working site.
SPORT_APP_MCP_TOKEN is loaded from .cursor/mcp.env by scripts/guided-workout-mcp.sh.
The same token must be GUIDED_WORKOUT_MCP_TOKEN on the server.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer

from app.schemas.guided_workout import GuidedBlock

logger = logging.getLogger(__name__)

INSTRUCTIONS = """
Тренировки пишутся на сервер sport-app (рабочий сайт), не в локальную базу.
Сначала list_athletes, потом list_schedule — там имя вида, MET и ккал.
Ленту пиши create_guided_workout и крепи к этому имени через activity
или attach_guided_workout. Калории считает вид в расписании, не лента.
Интервал идёт сам. Силовая ждёт отметку подхода.
Открытый блок идёт, пока атлет не скажет «готово».
Отдых, который тренер не написал, задай явно.
Не выдумывай вес или повторы.
cue раунда — фраза тренера целиком, без сжатия смысла.
Полный текст клади ещё и в source_text.
""".strip()

CREATE_DESCRIPTION = """
Записать атлету тренировку на сервере.
athlete — id, телефон или часть имени.
Если имя неоднозначно, вернётся список и запись не создастся.
kind=interval: work_sec, затем rest_sec, на каждый раунд в rounds.
У раунда своя cue. midpoint_cue — фраза на середине раунда.
kind=sets: атлет отмечает подход сам.
sets — reps, load_kg, note. rest_sec после каждого подхода.
kind=open: без таймера, пока атлет не нажмёт «готово».
Если тренер не написал отдых: мешок 60, база 120, пресс 60.
activity — имя вида из расписания, например бокс.
Тогда лента открывается с главной. MET и ккал остаются у вида.
""".strip()

mcp = MCPServer(
    "sport-app",
    instructions=INSTRUCTIONS,
    log_level="WARNING",
)


def _json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _blocks(blocks: list[GuidedBlock]) -> list[dict[str, Any]]:
    return [block.model_dump(mode="json", exclude_none=True) for block in blocks]


def _config() -> tuple[str, str] | str:
    base = os.environ.get("SPORT_APP_API_URL", "https://my.athlete-app.ru/api/v1").strip().rstrip("/")
    token = os.environ.get("SPORT_APP_MCP_TOKEN", "").strip()
    if not token:
        return "Нет SPORT_APP_MCP_TOKEN. Он лежит в .cursor/mcp.env и на сервере."
    return base, token


async def _call(method: str, path: str, body: dict[str, Any] | None = None) -> str:
    configured = _config()
    if isinstance(configured, str):
        return _json({"ok": False, "error": configured})
    base, token = configured
    try:
        async with httpx.AsyncClient(
            base_url=base,
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
        ) as client:
            response = await client.request(method, path, json=body)
    except httpx.HTTPError as exc:
        logger.exception("mcp request failed")
        return _json({"ok": False, "error": f"Сервер недоступен: {exc}"})
    try:
        payload = response.json()
    except json.JSONDecodeError:
        payload = {"detail": response.text}
    if response.status_code >= 400:
        detail = payload.get("detail", payload) if isinstance(payload, dict) else payload
        return _json({"ok": False, "error": detail, "status": response.status_code})
    if isinstance(payload, dict):
        return _json(payload)
    return _json({"ok": True, "result": payload})


@mcp.tool(
    description="Атлеты на сервере: id, имя, телефон. Пустой query — все.",
)
async def list_athletes(query: str = "") -> str:
    path = "/mcp/athletes"
    cleaned = query.strip()
    if cleaned:
        path = f"/mcp/athletes?{httpx.QueryParams({'query': cleaned})}"
    return await _call("GET", path)


@mcp.tool(description=CREATE_DESCRIPTION)
async def create_guided_workout(
    athlete: str,
    title: str,
    blocks: list[GuidedBlock],
    source_text: str = "",
    activity: str = "",
) -> str:
    return await _call(
        "POST",
        "/mcp/guided-workouts",
        {
            "athlete": athlete,
            "title": title,
            "source_text": source_text,
            "blocks": _blocks(blocks),
            "activity": activity,
        },
    )


@mcp.tool(description="Виды тренировок справочника: id, имя, MET. query — часть названия.")
async def search_activities(query: str = "", athlete: str = "") -> str:
    params: dict[str, str] = {}
    if query.strip():
        params["query"] = query.strip()
    if athlete.strip():
        params["athlete"] = athlete.strip()
    path = "/mcp/activities"
    if params:
        path = f"/mcp/activities?{httpx.QueryParams(params)}"
    return await _call("GET", path)


@mcp.tool(
    description=(
        "Поставить вид на уже занятый слот. day_of_week: 0 понедельник … 6 воскресенье."
    ),
)
async def assign_schedule_activity(
    athlete: str,
    day_of_week: int,
    start_time: str,
    activity_id: str,
) -> str:
    return await _call(
        "POST",
        "/mcp/schedule/activity",
        {
            "athlete": athlete,
            "day_of_week": day_of_week,
            "start_time": start_time,
            "activity_id": activity_id,
        },
    )


@mcp.tool(
    description="Засчитать слот в журнал: дата ГГГГ-ММ-ДД, время, activity_id, effort 1–10.",
)
async def complete_schedule_slot(
    athlete: str,
    occurrence_date: str,
    start_time: str,
    activity_id: str,
    effort: int = 5,
) -> str:
    return await _call(
        "POST",
        "/mcp/schedule/complete-slot",
        {
            "athlete": athlete,
            "occurrence_date": occurrence_date,
            "start_time": start_time,
            "activity_id": activity_id,
            "effort": effort,
        },
    )


@mcp.tool(description="Поменять усилие у уже засчитанного слота: дата, время, effort 1–10.")
async def update_schedule_slot_effort(
    athlete: str,
    occurrence_date: str,
    start_time: str,
    effort: int,
) -> str:
    return await _call(
        "POST",
        "/mcp/schedule/slot-effort",
        {
            "athlete": athlete,
            "occurrence_date": occurrence_date,
            "start_time": start_time,
            "effort": effort,
        },
    )


@mcp.tool(description="Расписание атлета: вид, MET, ккал и id ленты, если она прикреплена.")
async def list_schedule(athlete: str, days: int = 14) -> str:
    params = httpx.QueryParams({"athlete": athlete, "days": str(days)})
    return await _call("GET", f"/mcp/schedule?{params}")


@mcp.tool(description="Прикрепить готовую ленту к виду из расписания. activity — имя или id.")
async def attach_guided_workout(workout_id: str, activity: str) -> str:
    return await _call(
        "POST",
        f"/mcp/guided-workouts/{workout_id}/activity",
        {"activity": activity},
    )


@mcp.tool(description="Тренировки атлета на сервере: id, название и названия блоков.")
async def list_guided_workouts(athlete: str) -> str:
    params = httpx.QueryParams({"athlete": athlete})
    return await _call("GET", f"/mcp/guided-workouts?{params}")


@mcp.tool(description="Полная тренировка на сервере по id.")
async def get_guided_workout(workout_id: str) -> str:
    return await _call("GET", f"/mcp/guided-workouts/{workout_id}")


@mcp.tool(description="Заменить название, текст и блоки тренировки на сервере.")
async def replace_guided_workout(
    workout_id: str,
    title: str,
    blocks: list[GuidedBlock],
    source_text: str = "",
) -> str:
    return await _call(
        "PUT",
        f"/mcp/guided-workouts/{workout_id}",
        {"title": title, "source_text": source_text, "blocks": _blocks(blocks)},
    )


@mcp.tool(description="Удалить тренировку на сервере по id.")
async def delete_guided_workout(workout_id: str) -> str:
    return await _call("DELETE", f"/mcp/guided-workouts/{workout_id}")


def main() -> None:
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
