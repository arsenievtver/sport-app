from types import SimpleNamespace

import pytest

from app.services.coach_assistant_tools import (
    CoachAssistantError,
    CoachAssistantTools,
    normalize_hhmm,
    occupied_slots,
    parse_effort,
    pick_athlete,
)

ROSTER = [
    {"id": "11111111-1111-1111-1111-111111111111", "display_name": "Маша", "phone": "79001112233"},
    {"id": "22222222-2222-2222-2222-222222222222", "display_name": "Мария", "phone": "79004445566"},
    {"id": "33333333-3333-3333-3333-333333333333", "display_name": "Петя", "phone": None},
]


def test_parse_effort_requires_explicit_intensity() -> None:
    assert parse_effort(7) == 7
    assert parse_effort("Интенсивно") == 7
    assert parse_effort("максимум") == 10
    with pytest.raises(CoachAssistantError, match="интенсивность"):
        parse_effort(None)
    with pytest.raises(CoachAssistantError, match="от 1 до 10"):
        parse_effort(11)


def test_normalize_hhmm_pads_hour() -> None:
    assert normalize_hhmm("9:00") == "09:00"
    assert normalize_hhmm("19:05") == "19:05"


def test_occupied_slots_lists_who_is_on_the_week() -> None:
    slots = occupied_slots(
        {
            "cells": [
                {"date": "2026-12-16", "start_time": "19:00", "athlete": None},
                {
                    "date": "2026-12-15",
                    "day_of_week": 1,
                    "start_time": "10:00",
                    "athlete": {"display_name": "Маша С.", "athlete_id": "a1"},
                    "activity_name": "Бокс",
                },
            ]
        }
    )
    assert slots == [
        {
            "date": "2026-12-15",
            "day_of_week": 1,
            "start_time": "10:00",
            "athlete": "Маша С.",
            "athlete_id": "a1",
            "activity": "Бокс",
        }
    ]


def test_pick_athlete_rejects_foreign_and_ambiguous() -> None:
    picked = pick_athlete(ROSTER, "Петя")
    assert picked["display_name"] == "Петя"
    with pytest.raises(CoachAssistantError, match="не найден"):
        pick_athlete(ROSTER, "Чужой")
    with pytest.raises(CoachAssistantError, match="несколько"):
        pick_athlete(ROSTER, "Ма")


@pytest.mark.asyncio
async def test_write_without_confirm_does_not_mutate() -> None:
    coach = SimpleNamespace(id="coach")
    tools = CoachAssistantTools(db=None, coach=coach)  # type: ignore[arg-type]
    called = {"write": False}

    async def preview(name: str, args: dict) -> str:
        return f"preview {name}"

    async def boom(args: dict) -> dict:
        called["write"] = True
        return {"ok": True}

    tools._preview = preview  # type: ignore[method-assign]
    tools._tool_add_sessions = boom  # type: ignore[method-assign]

    result = await tools.call("add_sessions", {"athlete": "Маша", "count": 8})
    assert result["needs_confirm"] is True
    assert result["ok"] is False
    assert called["write"] is False

    confirmed = await tools.call("add_sessions", {"athlete": "Маша", "count": 8, "confirm": True})
    assert confirmed["ok"] is True
    assert called["write"] is True


@pytest.mark.asyncio
async def test_workout_type_without_confirm_does_not_mutate() -> None:
    coach = SimpleNamespace(id="coach")
    tools = CoachAssistantTools(db=None, coach=coach)  # type: ignore[arg-type]
    called = {"write": False}

    async def preview(name: str, args: dict) -> str:
        return "Создать вид «Утро». Средний MET 8, 20 мин."

    async def boom(args: dict) -> dict:
        called["write"] = True
        return {"ok": True}

    tools._preview = preview  # type: ignore[method-assign]
    tools._tool_create_workout_type = boom  # type: ignore[method-assign]

    result = await tools.call("create_workout_type", {"name": "Утро", "text": "бег 20 мин"})
    assert result["needs_confirm"] is True
    assert called["write"] is False
    assert "MET" in result["preview"]
