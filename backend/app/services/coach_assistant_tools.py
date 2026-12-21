"""Coach assistant tools. Every call is scoped to one coach."""

from __future__ import annotations

import json
import re
import uuid
from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import CoachAthleteLinkStatus
from app.models.user import AthleteProfile, CoachAthleteLink, CoachProfile, User
from app.models.activity_type import ActivityType
from app.schemas.athlete_weight import AthleteWeightMeasurementRequest
from app.schemas.custom_workout import CustomWorkoutCreateRequest, CustomWorkoutIntervalInput
from app.schemas.guided_workout import (
    CoachGuidedWorkoutAssignRequest,
    GuidedBlock,
    GuidedWorkoutValidationError,
)
from app.schemas.schedule import (
    CompleteScheduleSlotRequest,
    MoveScheduleSlotRequest,
    SetScheduleSlotRequest,
)
from app.services.activity_load import clamp_activity_effort
from app.services.activity_type import ActivityTypeService
from app.services.coach import CoachService
from app.services.coach_custom_workout import CoachCustomWorkoutService, calculate_weighted_average_met
from app.services.coach_guided_workout import CoachGuidedWorkoutService
from app.services.coach_workout_type_draft import CoachWorkoutTypeDraftService
from app.services.guided_tape_rules import tape_problems
from app.services.guided_workout import GuidedWorkoutService, workout_payload
from app.services.llm_chat import LlmToolSpec
from app.services.schedule import ScheduleService

WRITE_TOOLS = frozenset(
    {
        "set_template_slot",
        "clear_template_slot",
        "set_week_slot",
        "cancel_week_slot",
        "move_week_slot",
        "complete_schedule_slot",
        "add_sessions",
        "remove_sessions",
        "complete_session",
        "create_workout_type",
        "create_guided_workout",
        "replace_guided_workout",
        "delete_guided_workout",
        "add_weight",
    }
)

EFFORT_LABELS = {
    1: "очень легко",
    2: "легко",
    3: "спокойно",
    4: "умеренно",
    5: "средне",
    6: "выше среднего",
    7: "интенсивно",
    8: "очень интенсивно",
    9: "почти на максимум",
    10: "максимум",
}
EFFORT_BY_LABEL = {label: value for value, label in EFFORT_LABELS.items()}

DAY_NAMES = (
    "понедельник",
    "вторник",
    "среда",
    "четверг",
    "пятница",
    "суббота",
    "воскресенье",
)


class CoachAssistantError(ValueError):
    pass


def normalize_hhmm(value: str) -> str:
    parts = value.strip().split(":")
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise CoachAssistantError("Время нужно в формате ЧЧ:ММ")
    hour, minute = int(parts[0]), int(parts[1])
    if hour > 23 or minute > 59:
        raise CoachAssistantError("Время нужно в формате ЧЧ:ММ")
    return f"{hour:02d}:{minute:02d}"


def parse_iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise CoachAssistantError("Дата нужна в формате ГГГГ-ММ-ДД") from exc


def parse_effort(value: object) -> int:
    if value is None or (isinstance(value, str) and not value.strip()):
        raise CoachAssistantError(
            "Сначала спроси интенсивность кнопками: средне, интенсивно, почти на максимум или максимум."
        )
    if isinstance(value, str) and not value.strip().isdigit():
        mapped = EFFORT_BY_LABEL.get(value.strip().casefold().replace("ё", "е"))
        if mapped is None:
            raise CoachAssistantError("Интенсивность нужна числом от 1 до 10 или одной из кнопок.")
        return mapped
    try:
        effort = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise CoachAssistantError("Интенсивность нужна числом от 1 до 10.") from exc
    if effort < 1 or effort > 10:
        raise CoachAssistantError("Интенсивность нужна от 1 до 10.")
    return clamp_activity_effort(effort)


def effort_label(effort: int) -> str:
    return EFFORT_LABELS.get(clamp_activity_effort(effort), "средне")


def _sessions_phrase(count: int) -> str:
    value = abs(count)
    mod10 = value % 10
    mod100 = value % 100
    if mod10 == 1 and mod100 != 11:
        word = "занятие"
    elif mod10 in {2, 3, 4} and mod100 not in {12, 13, 14}:
        word = "занятия"
    else:
        word = "занятий"
    return f"{value} {word}"


def _phone_or_none(value: str) -> str | None:
    digits = re.sub(r"\D", "", value)
    if len(digits) < 10:
        return None
    if digits.startswith("8") and len(digits) == 11:
        digits = "7" + digits[1:]
    if len(digits) == 10:
        digits = "7" + digits
    if len(digits) == 11 and digits.startswith("7"):
        return digits
    return None


def pick_athlete(rows: list[dict[str, str | None]], query: str) -> dict[str, str | None]:
    cleaned = query.strip()
    if not cleaned:
        raise CoachAssistantError("Укажите атлета: id, телефон или имя")
    try:
        as_uuid = uuid.UUID(cleaned)
    except ValueError:
        as_uuid = None
    if as_uuid is not None:
        matches = [row for row in rows if row["id"] == str(as_uuid)]
    else:
        phone = _phone_or_none(cleaned)
        if phone is not None:
            matches = [row for row in rows if row.get("phone") == phone]
        else:
            needle = cleaned.casefold()
            matches = [row for row in rows if needle in (row.get("display_name") or "").casefold()]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise CoachAssistantError("Атлет не найден среди ваших клиентов")
    listed = ", ".join(f"{item['display_name']} ({item['id']})" for item in matches[:8])
    raise CoachAssistantError(f"Найдено несколько атлетов: {listed}")


def pick_named(rows: list[dict[str, str]], query: str, *, label: str) -> dict[str, str]:
    cleaned = query.strip()
    if not cleaned:
        raise CoachAssistantError(f"Укажите {label}")
    try:
        as_uuid = uuid.UUID(cleaned)
    except ValueError:
        as_uuid = None
    if as_uuid is not None:
        matches = [row for row in rows if row["id"] == str(as_uuid)]
    else:
        needle = cleaned.casefold()
        exact = [row for row in rows if (row.get("name") or "").casefold() == needle]
        matches = exact or [row for row in rows if needle in (row.get("name") or "").casefold()]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise CoachAssistantError(f"{label.capitalize()} не найден")
    listed = ", ".join(f"{item['name']} ({item['id']})" for item in matches[:8])
    raise CoachAssistantError(f"Найдено несколько вариантов ({label}): {listed}")


def occupied_slots(schedule: dict[str, Any]) -> list[dict[str, Any]]:
    slots: list[dict[str, Any]] = []
    for cell in schedule.get("cells") or []:
        if not isinstance(cell, dict):
            continue
        athlete = cell.get("athlete")
        if not isinstance(athlete, dict) or not athlete.get("display_name"):
            continue
        slots.append(
            {
                "date": cell.get("date"),
                "day_of_week": cell.get("day_of_week"),
                "start_time": cell.get("start_time"),
                "athlete": athlete.get("display_name"),
                "athlete_id": athlete.get("athlete_id"),
                "activity": cell.get("activity_name"),
            }
        )
    return slots


def _json_ready(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_json_ready(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_ready(item) for key, item in value.items()}
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


class CoachAssistantTools:
    def __init__(self, db: AsyncSession, coach: CoachProfile) -> None:
        self.db = db
        self.coach = coach
        self.coaches = CoachService(db)
        self.schedule = ScheduleService(db)
        self.guided = CoachGuidedWorkoutService(db)
        self.tapes = GuidedWorkoutService(db)
        self.activities = ActivityTypeService(db)
        self.custom_workouts = CoachCustomWorkoutService(db)
        self.workout_drafts = CoachWorkoutTypeDraftService(db)

    def specs(self) -> list[LlmToolSpec]:
        athlete = {
            "type": "string",
            "description": "id, телефон или часть имени атлета этого тренера",
        }
        confirm = {
            "type": "boolean",
            "description": (
                "true только после явного согласия тренера. Без него запись не выполняется."
            ),
        }
        return [
            LlmToolSpec(
                name="list_athletes",
                description=(
                    "Клиенты этого тренера: id, имя, баланс занятий. "
                    "query — часть имени или телефон."
                ),
                parameters={
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="get_athlete",
                description="Карточка клиента: баланс, цели, вес.",
                parameters={
                    "type": "object",
                    "properties": {"athlete": athlete},
                    "required": ["athlete"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="get_session_balance",
                description=(
                    "Баланс занятий клиента и активные пакеты начислений. "
                    "Это не деньги, а оставшиеся занятия."
                ),
                parameters={
                    "type": "object",
                    "properties": {"athlete": athlete},
                    "required": ["athlete"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="list_session_history",
                description="Начисления и списания занятий за месяц.",
                parameters={
                    "type": "object",
                    "properties": {
                        "athlete": athlete,
                        "year": {"type": "integer"},
                        "month": {"type": "integer"},
                    },
                    "required": ["athlete"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="get_week_schedule",
                description=(
                    "Кто на этой неделе: занятые слоты в occupied и полная сетка. "
                    "date — любой день этой недели, ГГГГ-ММ-ДД. Пусто — текущая неделя. "
                    "Это недельное расписание, не шаблон."
                ),
                parameters={
                    "type": "object",
                    "properties": {"date": {"type": "string"}},
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="get_template_schedule",
                description="Шаблон недели: постоянные слоты. day_of_week 0 = понедельник.",
                parameters={"type": "object", "properties": {}, "additionalProperties": False},
            ),
            LlmToolSpec(
                name="draft_workout_type",
                description=(
                    "Разобрать текст вида тренировки: интервалы, минуты и средний MET. "
                    "Ничего не записывает. Сначала спроси состав и минуты, потом вызови это. "
                    "text — состав, например «бег 20 мин, растяжка 10 мин»."
                ),
                parameters={
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                    "required": ["text"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="list_tape_targets",
                description=(
                    "Перед лентой: виды из расписания атлета на ближайшие 8 недель "
                    "и уже назначенные ленты. Если у вида есть лента, сначала спроси, заменить ли её."
                ),
                parameters={
                    "type": "object",
                    "properties": {"athlete": athlete},
                    "required": ["athlete"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="search_activities",
                description="Виды тренировок тренера: id, имя, MET. query — часть названия.",
                parameters={
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="list_guided_workouts",
                description=(
                    "Ленты тренировок. athlete необязателен: без него все ленты клиентов тренера."
                ),
                parameters={
                    "type": "object",
                    "properties": {"athlete": athlete},
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="get_guided_workout",
                description="Полная лента по id, только если атлет принадлежит этому тренеру.",
                parameters={
                    "type": "object",
                    "properties": {"workout_id": {"type": "string"}},
                    "required": ["workout_id"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="get_weight_dynamics",
                description="Последние измерения веса клиента.",
                parameters={
                    "type": "object",
                    "properties": {"athlete": athlete},
                    "required": ["athlete"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="set_template_slot",
                description=(
                    "Поставить клиента в шаблон недели. day_of_week 0 понедельник, "
                    "start_time ЧЧ:ММ, activity — имя или id вида."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "athlete": athlete,
                        "day_of_week": {"type": "integer"},
                        "start_time": {"type": "string"},
                        "activity": {"type": "string"},
                        "confirm": confirm,
                    },
                    "required": ["athlete", "day_of_week", "start_time", "activity"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="clear_template_slot",
                description="Снять слот из шаблона недели.",
                parameters={
                    "type": "object",
                    "properties": {
                        "day_of_week": {"type": "integer"},
                        "start_time": {"type": "string"},
                        "confirm": confirm,
                    },
                    "required": ["day_of_week", "start_time"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="set_week_slot",
                description=(
                    "Поставить клиента на одну дату. occurrence_date ГГГГ-ММ-ДД, start_time ЧЧ:ММ."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "athlete": athlete,
                        "occurrence_date": {"type": "string"},
                        "start_time": {"type": "string"},
                        "activity": {"type": "string"},
                        "confirm": confirm,
                    },
                    "required": ["athlete", "occurrence_date", "start_time", "activity"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="cancel_week_slot",
                description=(
                    "Отменить занятие на одну дату. Это не clear_week_slot: "
                    "слот не возвращается к шаблону, а снимается на эту дату."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "occurrence_date": {"type": "string"},
                        "start_time": {"type": "string"},
                        "confirm": confirm,
                    },
                    "required": ["occurrence_date", "start_time"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="move_week_slot",
                description=(
                    "Перенести занятие недели. Сначала get_week_schedule: найди слот "
                    "по имени, дню и времени. from_date и to_date — ГГГГ-ММ-ДД этой недели, "
                    "время ЧЧ:ММ. Пример: «перенеси Петю со среды 19:00 на четверг 18:00». "
                    "Шаблон этим инструментом не меняется."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "from_date": {"type": "string"},
                        "from_time": {"type": "string"},
                        "to_date": {"type": "string"},
                        "to_time": {"type": "string"},
                        "confirm": confirm,
                    },
                    "required": ["from_date", "from_time", "to_date", "to_time"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="complete_schedule_slot",
                description=(
                    "Отметить занятие из расписания прошедшим и списать одно занятие с баланса. "
                    "effort обязателен: 1–10. Если тренер не назвал интенсивность, сначала спроси кнопками. "
                    "Не подставляй среднюю сам."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "athlete": athlete,
                        "occurrence_date": {"type": "string"},
                        "start_time": {"type": "string"},
                        "activity": {"type": "string"},
                        "effort": {
                            "type": "integer",
                            "description": "Интенсивность 1–10. Средне 5, интенсивно 7, почти на максимум 9, максимум 10.",
                        },
                        "confirm": confirm,
                    },
                    "required": ["athlete", "occurrence_date", "start_time", "activity", "effort"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="add_sessions",
                description=(
                    "Начислить клиенту занятия на баланс, если занятия кончились. "
                    "Фраза «начисли 8» значит count=8. Это занятия, не деньги. "
                    "count от 1 до 999."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "athlete": athlete,
                        "count": {"type": "integer"},
                        "confirm": confirm,
                    },
                    "required": ["athlete", "count"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="remove_sessions",
                description=(
                    "Снять занятия с баланса, не отмечая тренировку выполненной. "
                    "«Убери 5 с баланса» значит count=5. Пройденные тренировки и отчёты не меняются. "
                    "Если тренер просит отметить занятие выполненным, это complete_session. "
                    "Если неясно, спроси: снять с баланса или засчитать тренировку."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "athlete": athlete,
                        "count": {"type": "integer"},
                        "confirm": confirm,
                    },
                    "required": ["athlete", "count"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="complete_session",
                description=(
                    "Отметить одно занятие выполненным: баланс минус 1, тренировка идёт в пройденные и отчёт. "
                    "Не используй, если тренер просит только убрать занятия с баланса."
                ),
                parameters={
                    "type": "object",
                    "properties": {"athlete": athlete, "confirm": confirm},
                    "required": ["athlete"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="create_workout_type",
                description=(
                    "Создать вид тренировки для расписания и калорий. "
                    "Это не лента. Передай text состава или готовые intervals из draft_workout_type. "
                    "name — название вида. Без confirm=true только превью с MET."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "text": {"type": "string"},
                        "intervals": {
                            "type": "array",
                            "description": (
                                "Интервалы вида: activity или source_activity_type_id, duration_min, label."
                            ),
                        },
                        "confirm": confirm,
                    },
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="create_guided_workout",
                description=(
                    "Собрать ленту тренировки для клиента. Фраза «собери ленту бокса». "
                    "blocks: kind interval|sets|open, title, cue. "
                    "interval: work_sec и rounds[{cue}]. Если тренер написал время, только interval. "
                    "sets: sets[{reps}] без выдуманного веса. "
                    "open: только title и cue, и только когда времени нет. "
                    "Отдых обязателен. Если в source_text нет отдыха, не вызывай инструмент: "
                    "спроси, сколько ставить таймер отдыха, и допиши ответ в source_text. "
                    "Не выдумывай вес, повторы и отдых. "
                    "Сначала list_tape_targets. activity — вид из расписания атлета на 8 недель. "
                    "Если у вида уже есть лента, replace_existing=true только после согласия заменить. "
                    "Без вида лента остаётся без привязки. Калории считает вид, не лента. "
                    "Если подходящего вида нет, сначала создай вид и поставь его в расписание."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "athlete": athlete,
                        "title": {"type": "string"},
                        "source_text": {"type": "string"},
                        "blocks": {"type": "array"},
                        "activity": {"type": "string"},
                        "replace_existing": {"type": "boolean"},
                        "confirm": confirm,
                    },
                    "required": ["athlete", "title", "blocks"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="replace_guided_workout",
                description="Заменить название, текст и блоки существующей ленты.",
                parameters={
                    "type": "object",
                    "properties": {
                        "workout_id": {"type": "string"},
                        "title": {"type": "string"},
                        "source_text": {"type": "string"},
                        "blocks": {"type": "array"},
                        "confirm": confirm,
                    },
                    "required": ["workout_id", "title", "blocks"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="delete_guided_workout",
                description="Удалить ленту клиента этого тренера.",
                parameters={
                    "type": "object",
                    "properties": {"workout_id": {"type": "string"}, "confirm": confirm},
                    "required": ["workout_id"],
                    "additionalProperties": False,
                },
            ),
            LlmToolSpec(
                name="add_weight",
                description="Записать вес клиента в кг.",
                parameters={
                    "type": "object",
                    "properties": {
                        "athlete": athlete,
                        "weight_kg": {"type": "number"},
                        "confirm": confirm,
                    },
                    "required": ["athlete", "weight_kg"],
                    "additionalProperties": False,
                },
            ),
        ]

    async def call(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        args = dict(arguments or {})
        handler = getattr(self, f"_tool_{name}", None)
        if handler is None:
            return {"ok": False, "error": f"Неизвестный инструмент: {name}"}
        try:
            if name in WRITE_TOOLS and not bool(args.get("confirm")):
                preview = await self._preview(name, args)
                return {
                    "ok": False,
                    "needs_confirm": True,
                    "tool": name,
                    "arguments": {key: value for key, value in args.items() if key != "confirm"},
                    "preview": preview,
                }
            result = await handler(args)
        except CoachAssistantError as exc:
            return {"ok": False, "error": str(exc)}
        except GuidedWorkoutValidationError as exc:
            return {"ok": False, "error": str(exc)}
        except HTTPException as exc:
            detail = exc.detail
            return {"ok": False, "error": detail if isinstance(detail, str) else str(detail)}
        except (TypeError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}
        if isinstance(result, dict):
            result.setdefault("ok", True)
            return _json_ready(result)
        return {"ok": True, "result": _json_ready(result)}

    async def roster(self) -> list[dict[str, str | None]]:
        result = await self.db.execute(
            select(CoachAthleteLink, AthleteProfile, User.phone)
            .join(AthleteProfile, AthleteProfile.id == CoachAthleteLink.athlete_id)
            .outerjoin(User, User.id == AthleteProfile.user_id)
            .where(
                CoachAthleteLink.coach_id == self.coach.id,
                CoachAthleteLink.status == CoachAthleteLinkStatus.active,
            )
            .order_by(AthleteProfile.display_name)
        )
        rows: list[dict[str, str | None]] = []
        for link, athlete, phone in result.all():
            rows.append(
                {
                    "id": str(athlete.id),
                    "display_name": athlete.display_name,
                    "phone": phone,
                    "sessions_balance": str(link.sessions_balance),
                }
            )
        return rows

    async def resolve_athlete(self, query: str) -> tuple[AthleteProfile, dict[str, str | None]]:
        picked = pick_athlete(await self.roster(), query)
        athlete = await self.db.get(AthleteProfile, uuid.UUID(str(picked["id"])))
        if athlete is None:
            raise CoachAssistantError("Атлет не найден среди ваших клиентов")
        return athlete, picked

    async def _activity_rows(self) -> list[dict[str, str]]:
        listed = await self.activities.list_for_coach(self.coach)
        return [{"id": str(item.id), "name": item.name_ru} for item in listed.items]

    async def resolve_activity(self, query: str) -> dict[str, str]:
        return pick_named(await self._activity_rows(), query, label="вид тренировки")

    async def _preview(self, name: str, args: dict[str, Any]) -> str:
        if name == "add_sessions":
            athlete, row = await self.resolve_athlete(str(args.get("athlete", "")))
            count = int(args.get("count") or 0)
            return (
                f"Начислить {athlete.display_name} {count} занятий. "
                f"Сейчас на балансе {row['sessions_balance']}."
            )
        if name == "remove_sessions":
            athlete, row = await self.resolve_athlete(str(args.get("athlete", "")))
            count = int(args.get("count") or 0)
            balance = int(row["sessions_balance"] or 0)
            if count < 1 or count > 999:
                raise CoachAssistantError("Число занятий должно быть от 1 до 999")
            if balance < count:
                raise CoachAssistantError(f"На балансе только {balance}")
            name = athlete.display_name.rstrip(".")
            return (
                f"Снять {_sessions_phrase(count)} с баланса {name}, без отметки о тренировке. "
                f"Сейчас на балансе {balance}. Станет {balance - count}."
            )
        if name == "complete_session":
            athlete, row = await self.resolve_athlete(str(args.get("athlete", "")))
            name = athlete.display_name.rstrip(".")
            return (
                f"Отметить занятие выполненным у {name}. "
                f"Сейчас на балансе {row['sessions_balance']}."
            )
        if name == "set_template_slot":
            athlete, _ = await self.resolve_athlete(str(args.get("athlete", "")))
            activity = await self.resolve_activity(str(args.get("activity", "")))
            day = int(args.get("day_of_week"))
            clock = normalize_hhmm(str(args.get("start_time", "")))
            day_name = DAY_NAMES[day] if 0 <= day <= 6 else str(day)
            return (
                f"Поставить {athlete.display_name} в шаблон: "
                f"{day_name} {clock}, {activity['name']}."
            )
        if name == "clear_template_slot":
            day = int(args.get("day_of_week"))
            clock = normalize_hhmm(str(args.get("start_time", "")))
            day_name = DAY_NAMES[day] if 0 <= day <= 6 else str(day)
            return f"Снять слот шаблона: {day_name} {clock}."
        if name == "set_week_slot":
            athlete, _ = await self.resolve_athlete(str(args.get("athlete", "")))
            activity = await self.resolve_activity(str(args.get("activity", "")))
            day = parse_iso_date(str(args.get("occurrence_date", "")))
            clock = normalize_hhmm(str(args.get("start_time", "")))
            return (
                f"Поставить {athlete.display_name} на {day.isoformat()} "
                f"{clock}, {activity['name']}."
            )
        if name == "cancel_week_slot":
            day = parse_iso_date(str(args.get("occurrence_date", "")))
            clock = normalize_hhmm(str(args.get("start_time", "")))
            return f"Отменить занятие {day.isoformat()} {clock} только на эту дату."
        if name == "move_week_slot":
            return (
                f"Перенести занятие с {args.get('from_date')} "
                f"{normalize_hhmm(str(args.get('from_time', '')))} "
                f"на {args.get('to_date')} {normalize_hhmm(str(args.get('to_time', '')))}."
            )
        if name == "complete_schedule_slot":
            athlete, row = await self.resolve_athlete(str(args.get("athlete", "")))
            activity = await self.resolve_activity(str(args.get("activity", "")))
            effort = parse_effort(args.get("effort"))
            name = athlete.display_name.rstrip(".")
            return (
                f"Отметить, что тренировка {name} прошла: {args.get('occurrence_date')} "
                f"{normalize_hhmm(str(args.get('start_time', '')))}, {activity['name']}. "
                f"Интенсивность: {effort_label(effort)}. "
                f"Баланс сейчас {row['sessions_balance']}."
            )
        if name == "create_workout_type":
            draft = await self._workout_type_draft(args)
            return self._workout_type_preview(draft)
        if name == "create_guided_workout":
            self._checked_tape(args)
            athlete, _ = await self.resolve_athlete(str(args.get("athlete", "")))
            athlete_name = athlete.display_name.rstrip(".")
            activity_name = str(args.get("activity") or "").strip()
            if not activity_name:
                return f"Записать ленту «{args.get('title')}» для {athlete_name} без привязки к виду."
            target = await self._tape_target(athlete.id, activity_name)
            if target.guided_workout_id and not bool(args.get("replace_existing")):
                raise CoachAssistantError(
                    f"У «{target.activity_name}» уже есть лента «{target.guided_title}». "
                    "Замените её или выберите другую тренировку."
                )
            if target.guided_workout_id:
                return (
                    f"Заменить ленту «{target.guided_title}» у {athlete_name} "
                    f"на «{args.get('title')}» для вида {target.activity_name}."
                )
            return (
                f"Записать ленту «{args.get('title')}» для {athlete_name} "
                f"и привязать к виду {target.activity_name}."
            )
        if name == "replace_guided_workout":
            self._checked_tape(args)
            return f"Заменить ленту {args.get('workout_id')} на «{args.get('title')}»."
        if name == "delete_guided_workout":
            return f"Удалить ленту {args.get('workout_id')}."
        if name == "add_weight":
            athlete, _ = await self.resolve_athlete(str(args.get("athlete", "")))
            return f"Записать вес {athlete.display_name}: {args.get('weight_kg')} кг."
        return "Подтвердите запись."

    async def _tool_list_athletes(self, args: dict[str, Any]) -> dict[str, Any]:
        rows = await self.roster()
        query = str(args.get("query") or "").strip()
        if query:
            needle = query.casefold()
            phone = _phone_or_none(query)
            rows = [
                row
                for row in rows
                if needle in (row.get("display_name") or "").casefold()
                or (phone is not None and row.get("phone") == phone)
                or row.get("id") == query
            ]
        return {
            "athletes": [
                {
                    "id": row["id"],
                    "display_name": row["display_name"],
                    "sessions_balance": int(row["sessions_balance"] or 0),
                }
                for row in rows
            ]
        }

    async def _tool_get_athlete(self, args: dict[str, Any]) -> dict[str, Any]:
        athlete, row = await self.resolve_athlete(str(args.get("athlete", "")))
        summaries = await self.coaches.list_athletes(self.coach)
        summary = next((item for item in summaries if item.athlete_id == athlete.id), None)
        payload = (
            summary.model_dump(mode="json")
            if summary is not None
            else {"athlete_id": str(athlete.id)}
        )
        payload["sessions_balance"] = int(row["sessions_balance"] or 0)
        return {"athlete": payload}

    async def _tool_get_session_balance(self, args: dict[str, Any]) -> dict[str, Any]:
        athlete, row = await self.resolve_athlete(str(args.get("athlete", "")))
        batches = await self.coaches.list_active_credit_batches(self.coach, athlete.id)
        return {
            "athlete_id": str(athlete.id),
            "display_name": athlete.display_name,
            "sessions_balance": int(row["sessions_balance"] or 0),
            "batches": [item.model_dump(mode="json") for item in batches],
        }

    async def _tool_list_session_history(self, args: dict[str, Any]) -> dict[str, Any]:
        athlete, _ = await self.resolve_athlete(str(args.get("athlete", "")))
        today = date.today()
        year = int(args.get("year") or today.year)
        month = int(args.get("month") or today.month)
        history = await self.coaches.list_session_history(
            self.coach, athlete.id, year=year, month=month
        )
        return {
            "athlete_id": str(athlete.id),
            "year": year,
            "month": month,
            "entries": [item.model_dump(mode="json") for item in history],
        }

    async def _tool_get_week_schedule(self, args: dict[str, Any]) -> dict[str, Any]:
        raw = str(args.get("date") or "").strip()
        target = parse_iso_date(raw) if raw else date.today()
        grid = await self.schedule.get_week_grid(self.coach, target)
        schedule = grid.model_dump(mode="json")
        return {"schedule": schedule, "occupied": occupied_slots(schedule)}

    async def _tool_get_template_schedule(self, args: dict[str, Any]) -> dict[str, Any]:
        _ = args
        grid = await self.schedule.get_template_grid(self.coach)
        return {"schedule": grid.model_dump(mode="json")}

    async def _tool_draft_workout_type(self, args: dict[str, Any]) -> dict[str, Any]:
        draft = await self.workout_drafts.draft(str(args.get("text") or ""))
        return {"draft": draft}

    async def _tool_list_tape_targets(self, args: dict[str, Any]) -> dict[str, Any]:
        athlete, _ = await self.resolve_athlete(str(args.get("athlete", "")))
        schedule = await self.guided.schedule_activities(self.coach, athlete.id)
        rows = await self.guided.list_for_coach(self.coach)
        tapes = [item for item in rows if item.athlete_id == athlete.id]
        return {
            "athlete_id": str(athlete.id),
            "display_name": athlete.display_name,
            "schedule": [item.model_dump(mode="json") for item in schedule],
            "tapes": [item.model_dump(mode="json") for item in tapes],
        }

    async def _tool_search_activities(self, args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query") or "").strip().casefold()
        listed = await self.activities.list_for_coach(self.coach)
        items = []
        for item in listed.items:
            if query and query not in item.name_ru.casefold():
                continue
            items.append({"id": str(item.id), "name": item.name_ru, "met_value": item.met_value})
            if len(items) >= 20:
                break
        return {"activities": items}

    async def _tool_list_guided_workouts(self, args: dict[str, Any]) -> dict[str, Any]:
        rows = await self.guided.list_for_coach(self.coach)
        athlete_query = str(args.get("athlete") or "").strip()
        if athlete_query:
            athlete, _ = await self.resolve_athlete(athlete_query)
            rows = [item for item in rows if item.athlete_id == athlete.id]
        return {"workouts": [item.model_dump(mode="json") for item in rows]}

    async def _owned_workout(self, workout_id: str):
        try:
            parsed = uuid.UUID(workout_id)
        except ValueError as exc:
            raise CoachAssistantError("Некорректный id ленты") from exc
        try:
            row = await self.tapes.get(parsed)
        except GuidedWorkoutValidationError as exc:
            raise CoachAssistantError("Тренировка не найдена") from exc
        await self.guided._require_athlete(self.coach, row.athlete_id)
        return row

    async def _tool_get_guided_workout(self, args: dict[str, Any]) -> dict[str, Any]:
        row = await self._owned_workout(str(args.get("workout_id", "")))
        return {"workout": workout_payload(row)}

    async def _tool_get_weight_dynamics(self, args: dict[str, Any]) -> dict[str, Any]:
        athlete, _ = await self.resolve_athlete(str(args.get("athlete", "")))
        dynamics = await self.coaches.get_athlete_weight_dynamics(self.coach, athlete.id)
        return {"weight": dynamics.model_dump(mode="json")}

    async def _tool_set_template_slot(self, args: dict[str, Any]) -> dict[str, Any]:
        athlete, _ = await self.resolve_athlete(str(args.get("athlete", "")))
        activity = await self.resolve_activity(str(args.get("activity", "")))
        grid = await self.schedule.set_slot(
            self.coach,
            SetScheduleSlotRequest(
                day_of_week=int(args["day_of_week"]),
                start_time=normalize_hhmm(str(args.get("start_time", ""))),
                athlete_id=athlete.id,
                activity_type_id=uuid.UUID(activity["id"]),
            ),
        )
        return {"schedule": grid.model_dump(mode="json")}

    async def _tool_clear_template_slot(self, args: dict[str, Any]) -> dict[str, Any]:
        grid = await self.schedule.set_slot(
            self.coach,
            SetScheduleSlotRequest(
                day_of_week=int(args["day_of_week"]),
                start_time=normalize_hhmm(str(args.get("start_time", ""))),
                athlete_id=None,
                activity_type_id=None,
            ),
        )
        return {"schedule": grid.model_dump(mode="json")}

    async def _tool_set_week_slot(self, args: dict[str, Any]) -> dict[str, Any]:
        athlete, _ = await self.resolve_athlete(str(args.get("athlete", "")))
        activity = await self.resolve_activity(str(args.get("activity", "")))
        occurrence = parse_iso_date(str(args.get("occurrence_date", "")))
        grid = await self.schedule.set_slot(
            self.coach,
            SetScheduleSlotRequest(
                day_of_week=occurrence.weekday(),
                start_time=normalize_hhmm(str(args.get("start_time", ""))),
                athlete_id=athlete.id,
                activity_type_id=uuid.UUID(activity["id"]),
                occurrence_date=occurrence,
            ),
        )
        return {"schedule": grid.model_dump(mode="json")}

    async def _tool_cancel_week_slot(self, args: dict[str, Any]) -> dict[str, Any]:
        occurrence = parse_iso_date(str(args.get("occurrence_date", "")))
        grid = await self.schedule.set_slot(
            self.coach,
            SetScheduleSlotRequest(
                day_of_week=occurrence.weekday(),
                start_time=normalize_hhmm(str(args.get("start_time", ""))),
                athlete_id=None,
                activity_type_id=None,
                occurrence_date=occurrence,
            ),
        )
        return {"schedule": grid.model_dump(mode="json")}

    async def _tool_move_week_slot(self, args: dict[str, Any]) -> dict[str, Any]:
        grid = await self.schedule.move_week_slot(
            self.coach,
            MoveScheduleSlotRequest(
                from_date=parse_iso_date(str(args.get("from_date", ""))),
                from_time=normalize_hhmm(str(args.get("from_time", ""))),
                to_date=parse_iso_date(str(args.get("to_date", ""))),
                to_time=normalize_hhmm(str(args.get("to_time", ""))),
            ),
        )
        return {"schedule": grid.model_dump(mode="json")}

    async def _tool_complete_schedule_slot(self, args: dict[str, Any]) -> dict[str, Any]:
        athlete, _ = await self.resolve_athlete(str(args.get("athlete", "")))
        activity = await self.resolve_activity(str(args.get("activity", "")))
        effort = parse_effort(args.get("effort"))
        result = await self.schedule.complete_schedule_slot(
            self.coach,
            CompleteScheduleSlotRequest(
                athlete_id=athlete.id,
                occurrence_date=parse_iso_date(str(args.get("occurrence_date", ""))),
                start_time=normalize_hhmm(str(args.get("start_time", ""))),
                activity_type_id=uuid.UUID(activity["id"]),
                effort=effort,
            ),
        )
        return {"completion": result.model_dump(mode="json")}

    async def _tool_add_sessions(self, args: dict[str, Any]) -> dict[str, Any]:
        athlete, _ = await self.resolve_athlete(str(args.get("athlete", "")))
        count = int(args.get("count") or 0)
        if count < 1 or count > 999:
            raise CoachAssistantError("Число занятий должно быть от 1 до 999")
        result = await self.coaches.add_sessions(self.coach, athlete.id, count)
        return {"sessions": result.model_dump(mode="json")}

    async def _tool_remove_sessions(self, args: dict[str, Any]) -> dict[str, Any]:
        athlete, _ = await self.resolve_athlete(str(args.get("athlete", "")))
        count = int(args.get("count") or 0)
        result = await self.coaches.remove_sessions(self.coach, athlete.id, count)
        return {"sessions": result.model_dump(mode="json")}

    async def _tool_complete_session(self, args: dict[str, Any]) -> dict[str, Any]:
        athlete, _ = await self.resolve_athlete(str(args.get("athlete", "")))
        result = await self.coaches.complete_session(self.coach, athlete.id)
        return {"sessions": result.model_dump(mode="json")}

    def _checked_tape(self, args: dict[str, Any]) -> list[GuidedBlock]:
        blocks = [GuidedBlock.model_validate(block) for block in (args.get("blocks") or [])]
        problems = tape_problems(str(args.get("source_text") or ""), blocks)
        if problems:
            raise CoachAssistantError(problems[0])
        return blocks

    async def _tool_create_workout_type(self, args: dict[str, Any]) -> dict[str, Any]:
        draft = await self._workout_type_draft(args)
        created = await self.custom_workouts.create(
            self.coach,
            CustomWorkoutCreateRequest(
                name=str(draft["name"]),
                intervals=[
                    CustomWorkoutIntervalInput(
                        source_activity_type_id=uuid.UUID(str(item["source_activity_type_id"])),
                        duration_min=int(item["duration_min"]),
                        label=(str(item.get("label") or "").strip()[:120] or None),
                    )
                    for item in draft["intervals"]
                ],
            ),
        )
        return {"workout": created.model_dump(mode="json")}

    async def _tool_create_guided_workout(self, args: dict[str, Any]) -> dict[str, Any]:
        athlete, _ = await self.resolve_athlete(str(args.get("athlete", "")))
        blocks = self._checked_tape(args)
        activity_id = None
        activity_name = str(args.get("activity") or "").strip()
        replace_existing = bool(args.get("replace_existing"))
        if activity_name:
            target = await self._tape_target(athlete.id, activity_name)
            if target.guided_workout_id and not replace_existing:
                raise CoachAssistantError(
                    f"У «{target.activity_name}» уже есть лента «{target.guided_title}». "
                    "Замените её или выберите другую тренировку."
                )
            activity_id = target.activity_type_id
        created = await self.guided.assign(
            self.coach,
            CoachGuidedWorkoutAssignRequest(
                athlete_id=athlete.id,
                title=str(args.get("title") or ""),
                source_text=str(args.get("source_text") or "") or None,
                blocks=blocks,
                activity_type_id=activity_id,
                replace_existing=replace_existing,
            ),
        )
        return {"workout": created.model_dump(mode="json")}

    async def _tool_replace_guided_workout(self, args: dict[str, Any]) -> dict[str, Any]:
        row = await self._owned_workout(str(args.get("workout_id", "")))
        blocks = [block.model_dump(mode="json") for block in self._checked_tape(args)]
        replaced = await self.tapes.replace(
            row.id,
            str(args.get("title") or ""),
            str(args.get("source_text") or ""),
            blocks,
        )
        return {"workout": workout_payload(replaced)}

    async def _tool_delete_guided_workout(self, args: dict[str, Any]) -> dict[str, Any]:
        row = await self._owned_workout(str(args.get("workout_id", "")))
        await self.guided.delete(self.coach, row.id)
        return {"deleted": str(row.id)}

    async def _workout_type_draft(self, args: dict[str, Any]) -> dict[str, Any]:
        raw_intervals = args.get("intervals")
        if isinstance(raw_intervals, list) and raw_intervals:
            intervals = [await self._resolve_workout_interval(item) for item in raw_intervals]
            average_met, total_duration, total_load = calculate_weighted_average_met(
                [(float(item["met_value"]), int(item["duration_min"])) for item in intervals]
            )
            name = str(args.get("name") or "").strip() or "Тренировка"
            return {
                "name": name[:200],
                "average_met": average_met,
                "total_duration_min": total_duration,
                "total_load_met_minutes": total_load,
                "intervals": intervals,
                "warnings": [],
            }
        text = str(args.get("text") or "").strip()
        if not text:
            raise CoachAssistantError("Опишите состав вида: упражнения и минуты")
        draft = await self.workout_drafts.draft(text)
        name = str(args.get("name") or "").strip()
        if name:
            draft["name"] = name[:200]
        if not draft.get("intervals"):
            raise CoachAssistantError("Не удалось собрать вид из этого текста")
        return draft

    async def _resolve_workout_interval(self, raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raise CoachAssistantError("Интервал вида должен быть объектом")
        query = str(raw.get("source_activity_type_id") or raw.get("activity") or "").strip()
        activity = await self._resolve_catalog_activity(query)
        try:
            duration = int(raw.get("duration_min"))
        except (TypeError, ValueError) as exc:
            raise CoachAssistantError("У интервала нужны минуты") from exc
        if duration < 5 or duration > 600:
            raise CoachAssistantError("Длительность интервала — от 5 до 600 минут")
        label = str(raw.get("label") or "").strip() or None
        return {
            "source_activity_type_id": activity["id"],
            "activity": activity["name"],
            "met_value": activity["met_value"],
            "duration_min": duration,
            "label": label,
        }

    async def _resolve_catalog_activity(self, query: str) -> dict[str, Any]:
        result = await self.db.execute(
            select(ActivityType).where(
                ActivityType.is_active.is_(True),
                ActivityType.owner_coach_id.is_(None),
            )
        )
        rows = [
            {
                "id": str(row.id),
                "name": row.name_ru,
                "name_en": row.name_en,
                "met_value": row.met_value,
            }
            for row in result.scalars().all()
        ]
        cleaned = query.strip()
        if not cleaned:
            raise CoachAssistantError("Укажите активность интервала")
        try:
            as_uuid = uuid.UUID(cleaned)
        except ValueError:
            as_uuid = None
        if as_uuid is not None:
            matches = [row for row in rows if row["id"] == str(as_uuid)]
        else:
            needle = cleaned.casefold()
            exact = [
                row
                for row in rows
                if row["name"].casefold() == needle or row["name_en"].casefold() == needle
            ]
            matches = exact or [
                row
                for row in rows
                if needle in row["name"].casefold() or needle in row["name_en"].casefold()
            ]
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise CoachAssistantError("Активность интервала не найдена в справочнике")
        listed = ", ".join(item["name"] for item in matches[:8])
        raise CoachAssistantError(f"Найдено несколько активностей: {listed}")

    def _workout_type_preview(self, draft: dict[str, Any]) -> str:
        lines = [f"Создать вид «{draft['name']}»."]
        for item in draft.get("intervals") or []:
            label = str(item.get("label") or item.get("activity") or "").strip()
            lines.append(
                f"{item.get('duration_min')} мин — {item.get('activity')}"
                + (f" ({label})" if label and label != item.get("activity") else "")
                + f", MET {item.get('met_value')}."
            )
        lines.append(
            f"Средний MET {draft.get('average_met')}, {draft.get('total_duration_min')} мин."
        )
        for warning in draft.get("warnings") or []:
            lines.append(str(warning))
        return "\n".join(lines)

    async def _tape_target(self, athlete_id: uuid.UUID, activity_name: str):
        activity = await self.resolve_activity(activity_name)
        options = await self.guided.schedule_activities(self.coach, athlete_id)
        for item in options:
            if str(item.activity_type_id) == activity["id"]:
                return item
        raise CoachAssistantError(
            f"«{activity['name']}» нет в расписании атлета на ближайшие 8 недель. "
            "Сначала поставьте вид в расписании или оставьте ленту без вида."
        )

    async def _tool_add_weight(self, args: dict[str, Any]) -> dict[str, Any]:
        athlete, _ = await self.resolve_athlete(str(args.get("athlete", "")))
        result = await self.coaches.add_athlete_weight_measurement(
            self.coach,
            athlete.id,
            AthleteWeightMeasurementRequest(weight_kg=float(args.get("weight_kg"))),
        )
        return {"weight": result.model_dump(mode="json")}


def dumps_tool_result(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)
