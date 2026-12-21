"""sport-app MCP. Talks to the sport-app API, not to a local database.

SPORT_APP_API_URL defaults to the working site.
SPORT_APP_MCP_TOKEN is loaded from .cursor/mcp.env by scripts/guided-workout-mcp.sh.
The same token must be GUIDED_WORKOUT_MCP_TOKEN on the server.
The server also needs GUIDED_WORKOUT_MCP_COACH_ID of the coach this token may see.

Default transport is stdio. Pass --http to serve Streamable HTTP on 127.0.0.1:8765/mcp.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer

logger = logging.getLogger(__name__)

INSTRUCTIONS = """
Ты помощник одного тренера sport-app. Видишь только его клиентов.
Сначала list_athletes или get_week_schedule. Время всегда ЧЧ:ММ, например 09:00.
day_of_week: 0 понедельник.
«Кто на этой неделе» — get_week_schedule, смотри occupied.
«Начисли 8» — add_sessions, это занятия, не деньги.
«Перенеси Петю со среды 19:00 на четверг 18:00» — сначала неделя, потом move_week_slot.
«Собери тренировку» — сначала уточни: вид, лента или оба.
Вид: draft_workout_type, затем create_workout_type после «да».
Лента: list_tape_targets, затем create_guided_workout.
«Собери ленту и повесь на слот» — create_guided_workout с activity этого слота.
Если такого слота ещё нет — сначала set_week_slot. Если слот уже стоит, расписание не меняй.
Лента и вид тренировки — разные вещи. Калории считает вид в расписании, не лента.
Баланс — оставшиеся занятия, не деньги. Начисление: add_sessions.
Снять с баланса без тренировки: remove_sessions. Отметить выполненным: complete_session.
Отмена одной даты: cancel_week_slot. clear_template_slot снимает постоянный слот.
Любая запись сначала без confirm: инструмент вернёт превью. Покажи его тренеру.
Пиши с confirm=true только после явного «да».
Не выдумывай вес, повторы и чужих атлетов.
Если имя неоднозначно, уточни, не выбирай сам.
Лента: время из текста — interval с work_sec. open только когда времени нет.
Отдых обязателен. Если его нет, спроси сколько ставить таймер отдыха и допиши ответ в source_text.
""".strip()

mcp = MCPServer(
    "sport-app",
    instructions=INSTRUCTIONS,
    log_level="WARNING",
)


def _json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _config() -> tuple[str, str] | str:
    base = os.environ.get("SPORT_APP_API_URL", "https://my.athlete-app.ru/api/v1").strip().rstrip("/")
    token = os.environ.get("SPORT_APP_MCP_TOKEN", "").strip()
    if not token:
        return "Нет SPORT_APP_MCP_TOKEN. Он лежит в .cursor/mcp.env и на сервере."
    return base, token


async def _call_tool(name: str, arguments: dict[str, Any] | None = None) -> str:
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
            response = await client.post(f"/mcp/tools/{name}", json=arguments or {})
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


@mcp.tool(description="Клиенты этого тренера: id, имя, баланс занятий. query — часть имени.")
async def list_athletes(query: str = "") -> str:
    return await _call_tool("list_athletes", {"query": query})


@mcp.tool(description="Карточка клиента: баланс, цели, данные профиля.")
async def get_athlete(athlete: str) -> str:
    return await _call_tool("get_athlete", {"athlete": athlete})


@mcp.tool(description="Баланс занятий и активные пакеты. Это занятия, не деньги.")
async def get_session_balance(athlete: str) -> str:
    return await _call_tool("get_session_balance", {"athlete": athlete})


@mcp.tool(description="Начисления и списания занятий за месяц.")
async def list_session_history(athlete: str, year: int = 0, month: int = 0) -> str:
    args: dict[str, Any] = {"athlete": athlete}
    if year:
        args["year"] = year
    if month:
        args["month"] = month
    return await _call_tool("list_session_history", args)


@mcp.tool(
    description=(
        "Кто на этой неделе: occupied и сетка. date — ГГГГ-ММ-ДД, пусто — текущая неделя."
    )
)
async def get_week_schedule(date: str = "") -> str:
    return await _call_tool("get_week_schedule", {"date": date})


@mcp.tool(description="Шаблон недели. day_of_week 0 = понедельник.")
async def get_template_schedule() -> str:
    return await _call_tool("get_template_schedule", {})


@mcp.tool(description="Виды тренировок: id, имя, MET.")
async def search_activities(query: str = "") -> str:
    return await _call_tool("search_activities", {"query": query})


@mcp.tool(description="Разобрать текст вида: интервалы, минуты и средний MET. Ничего не записывает.")
async def draft_workout_type(text: str) -> str:
    return await _call_tool("draft_workout_type", {"text": text})


@mcp.tool(description="Виды из расписания атлета на 8 недель и уже назначенные ленты.")
async def list_tape_targets(athlete: str) -> str:
    return await _call_tool("list_tape_targets", {"athlete": athlete})


@mcp.tool(
    description=(
        "Создать вид тренировки для расписания и калорий. "
        "text — состав, либо intervals из черновика. Без confirm=true только превью."
    )
)
async def create_workout_type(
    name: str = "",
    text: str = "",
    intervals: list[dict[str, Any]] | None = None,
    confirm: bool = False,
) -> str:
    payload: dict[str, Any] = {"name": name, "text": text, "confirm": confirm}
    if intervals:
        payload["intervals"] = intervals
    return await _call_tool("create_workout_type", payload)


@mcp.tool(description="Ленты тренировок. athlete можно не указывать.")
async def list_guided_workouts(athlete: str = "") -> str:
    return await _call_tool("list_guided_workouts", {"athlete": athlete})


@mcp.tool(description="Полная лента по id.")
async def get_guided_workout(workout_id: str) -> str:
    return await _call_tool("get_guided_workout", {"workout_id": workout_id})


@mcp.tool(description="Динамика веса клиента.")
async def get_weight_dynamics(athlete: str) -> str:
    return await _call_tool("get_weight_dynamics", {"athlete": athlete})


@mcp.tool(description="Поставить клиента в шаблон. Без confirm=true только превью.")
async def set_template_slot(
    athlete: str,
    day_of_week: int,
    start_time: str,
    activity: str,
    confirm: bool = False,
) -> str:
    return await _call_tool(
        "set_template_slot",
        {
            "athlete": athlete,
            "day_of_week": day_of_week,
            "start_time": start_time,
            "activity": activity,
            "confirm": confirm,
        },
    )


@mcp.tool(description="Снять слот шаблона. Без confirm=true только превью.")
async def clear_template_slot(day_of_week: int, start_time: str, confirm: bool = False) -> str:
    return await _call_tool(
        "clear_template_slot",
        {"day_of_week": day_of_week, "start_time": start_time, "confirm": confirm},
    )


@mcp.tool(description="Поставить клиента на одну дату. Без confirm=true только превью.")
async def set_week_slot(
    athlete: str,
    occurrence_date: str,
    start_time: str,
    activity: str,
    confirm: bool = False,
) -> str:
    return await _call_tool(
        "set_week_slot",
        {
            "athlete": athlete,
            "occurrence_date": occurrence_date,
            "start_time": start_time,
            "activity": activity,
            "confirm": confirm,
        },
    )


@mcp.tool(description="Отменить занятие на одну дату. Без confirm=true только превью.")
async def cancel_week_slot(occurrence_date: str, start_time: str, confirm: bool = False) -> str:
    return await _call_tool(
        "cancel_week_slot",
        {"occurrence_date": occurrence_date, "start_time": start_time, "confirm": confirm},
    )


@mcp.tool(
    description=(
        "Перенести занятие недели. Сначала найди слот в get_week_schedule. "
        "Даты ГГГГ-ММ-ДД, время ЧЧ:ММ. Без confirm=true только превью."
    )
)
async def move_week_slot(
    from_date: str,
    from_time: str,
    to_date: str,
    to_time: str,
    confirm: bool = False,
) -> str:
    return await _call_tool(
        "move_week_slot",
        {
            "from_date": from_date,
            "from_time": from_time,
            "to_date": to_date,
            "to_time": to_time,
            "confirm": confirm,
        },
    )


@mcp.tool(
    description=(
        "Отметить занятие из расписания прошедшим. effort обязателен, 1–10. "
        "Без confirm=true только превью."
    )
)
async def complete_schedule_slot(
    athlete: str,
    occurrence_date: str,
    start_time: str,
    activity: str,
    effort: int,
    confirm: bool = False,
) -> str:
    return await _call_tool(
        "complete_schedule_slot",
        {
            "athlete": athlete,
            "occurrence_date": occurrence_date,
            "start_time": start_time,
            "activity": activity,
            "effort": effort,
            "confirm": confirm,
        },
    )


@mcp.tool(
    description=(
        "Начислить занятия на баланс. «Начисли 8» значит count=8. "
        "Без confirm=true только превью."
    )
)
async def add_sessions(athlete: str, count: int, confirm: bool = False) -> str:
    return await _call_tool(
        "add_sessions",
        {"athlete": athlete, "count": count, "confirm": confirm},
    )


@mcp.tool(
    description=(
        "Снять занятия с баланса, не отмечая тренировку выполненной. "
        "«Убери 5 с баланса» значит count=5. Без confirm=true только превью."
    )
)
async def remove_sessions(athlete: str, count: int, confirm: bool = False) -> str:
    return await _call_tool(
        "remove_sessions",
        {"athlete": athlete, "count": count, "confirm": confirm},
    )


@mcp.tool(description="Списать одно занятие вручную. Без confirm=true только превью.")
async def complete_session(athlete: str, confirm: bool = False) -> str:
    return await _call_tool("complete_session", {"athlete": athlete, "confirm": confirm})


@mcp.tool(
    description=(
        "Собрать ленту. blocks: kind interval|sets|open, title, cue. "
        "Время из текста — interval с work_sec. open только когда времени нет. "
        "Отдых обязателен: если его нет в source_text, сначала спроси тренера. "
        "Не выдумывай вес, повторы и отдых. На слот вешается отдельно через set_week_slot. "
        "Без confirm=true только превью."
    )
)
async def create_guided_workout(
    athlete: str,
    title: str,
    blocks: list[dict[str, Any]],
    source_text: str = "",
    activity: str = "",
    replace_existing: bool = False,
    confirm: bool = False,
) -> str:
    return await _call_tool(
        "create_guided_workout",
        {
            "athlete": athlete,
            "title": title,
            "blocks": blocks,
            "source_text": source_text,
            "activity": activity,
            "replace_existing": replace_existing,
            "confirm": confirm,
        },
    )


@mcp.tool(description="Заменить ленту. Без confirm=true только превью.")
async def replace_guided_workout(
    workout_id: str,
    title: str,
    blocks: list[dict[str, Any]],
    source_text: str = "",
    confirm: bool = False,
) -> str:
    return await _call_tool(
        "replace_guided_workout",
        {
            "workout_id": workout_id,
            "title": title,
            "blocks": blocks,
            "source_text": source_text,
            "confirm": confirm,
        },
    )


@mcp.tool(description="Удалить ленту. Без confirm=true только превью.")
async def delete_guided_workout(workout_id: str, confirm: bool = False) -> str:
    return await _call_tool("delete_guided_workout", {"workout_id": workout_id, "confirm": confirm})


@mcp.tool(
    description=(
        "Журнал помощника тренера. days 1–30, limit до 100. "
        "outcome: answered, choices, preview, confirmed, cancelled, error. "
        "Только чтение. Старые записи удаляются сами."
    )
)
async def list_assistant_logs(
    days: int = 7,
    limit: int = 30,
    query: str = "",
    outcome: str = "",
) -> str:
    return await _call_tool(
        "list_assistant_logs",
        {"days": days, "limit": limit, "query": query, "outcome": outcome},
    )


@mcp.tool(description="Сводка журнала помощника: исходы, ошибки инструментов, вопросы без кнопок.")
async def assistant_log_stats(days: int = 7) -> str:
    return await _call_tool("assistant_log_stats", {"days": days})


@mcp.tool(description="Записать вес клиента. Без confirm=true только превью.")
async def add_weight(athlete: str, weight_kg: float, confirm: bool = False) -> str:
    return await _call_tool(
        "add_weight",
        {"athlete": athlete, "weight_kg": weight_kg, "confirm": confirm},
    )


def _authorized(scope_headers: list[tuple[bytes, bytes]], expected: str) -> bool:
    presented = ""
    for key, value in scope_headers:
        if key == b"authorization":
            presented = value.decode().strip()
            break
    prefix = "Bearer "
    if not presented.startswith(prefix):
        return False
    token = presented[len(prefix) :].strip()
    if len(token) != len(expected):
        return False
    import secrets

    return secrets.compare_digest(token, expected)


def _run_http() -> None:
    import uvicorn

    token = os.environ.get("SPORT_APP_MCP_TOKEN", "").strip()
    if not token:
        raise SystemExit("Нет SPORT_APP_MCP_TOKEN")
    inner = mcp.streamable_http_app(streamable_http_path="/mcp", stateless_http=True)

    async def app(scope, receive, send):  # type: ignore[no-untyped-def]
        if scope["type"] == "http" and not _authorized(scope.get("headers") or [], token):
            body = b'{"ok":false,"error":"Unauthorized"}'
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [(b"content-type", b"application/json")],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        await inner(scope, receive, send)

    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")


def main() -> None:
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    if "--http" in sys.argv:
        _run_http()
        return
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
