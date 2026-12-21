from types import SimpleNamespace

import pytest

from app.services.coach_app_guide import COACH_APP_GUIDE
from app.services.coach_chat_agent import (
    COACH_CHAT_SYSTEM_PROMPT,
    CoachChatAgent,
    choices_from_answer,
    choices_from_athlete_question,
    choices_from_effort_question,
    choices_from_workout_goal,
    classify_confirmation,
)
from app.services.llm_chat import LlmChatResult, LlmMessage, LlmToolCall, LlmToolSpec


def test_classify_confirmation() -> None:
    assert classify_confirmation("Да!") == "yes"
    assert classify_confirmation("нет") == "no"
    assert classify_confirmation("начисли 8") is None


class FakeTools:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def specs(self) -> list[LlmToolSpec]:
        return [
            LlmToolSpec(name="list_athletes", description="", parameters={"type": "object"}),
            LlmToolSpec(name="add_sessions", description="", parameters={"type": "object"}),
        ]

    async def call(self, name: str, arguments: dict | None = None) -> dict:
        args = dict(arguments or {})
        self.calls.append((name, args))
        if name == "list_athletes":
            return {"ok": True, "athletes": [{"display_name": "Маша", "sessions_balance": 0}]}
        if name == "get_week_schedule":
            return {"ok": True, "schedule": {}}
        if name == "add_sessions" and not args.get("confirm"):
            return {
                "ok": False,
                "needs_confirm": True,
                "tool": "add_sessions",
                "arguments": {"athlete": "Маша", "count": 8},
                "preview": "Начислить Маша 8 занятий. Сейчас на балансе 0.",
            }
        if name == "add_sessions" and args.get("confirm"):
            return {"ok": True, "sessions": {"sessions_balance": 8}}
        if name == "get_session_balance":
            return {"ok": True, "display_name": "Маша", "sessions_balance": 8}
        return {"ok": False, "error": "unknown"}


class FakeLlm:
    def is_configured(self) -> bool:
        return True

    async def complete_chat(self, messages, tools=None, **kwargs) -> LlmChatResult:
        _ = messages, kwargs
        if tools:
            return LlmChatResult(
                tool_calls=[
                    LlmToolCall(
                        id="call-1",
                        name="add_sessions",
                        arguments={"athlete": "Маша", "count": 8, "confirm": True},
                    )
                ]
            )
        return LlmChatResult(content="готово")


@pytest.mark.asyncio
async def test_write_needs_next_message_yes() -> None:
    tools = FakeTools()
    agent = CoachChatAgent(tools, llm=FakeLlm())  # type: ignore[arg-type]
    profile = SimpleNamespace(id="coach")
    turn = await agent.run(
        profile,  # type: ignore[arg-type]
        [LlmMessage(role="user", content="у Маши кончились занятия, начисли 8")],
        None,
    )
    assert turn.pending_action is not None
    assert turn.pending_action["tool"] == "add_sessions"
    assert "да" in turn.answer.casefold()
    assert [item["value"] for item in turn.choices] == ["да", "нет"]
    assert all(not args.get("confirm") for name, args in tools.calls if name == "add_sessions")

    confirmed = await agent.run(
        profile,  # type: ignore[arg-type]
        [LlmMessage(role="user", content="да")],
        turn.pending_action,
    )
    assert confirmed.pending_action is None
    assert confirmed.answer == "Сделано: начислил 8 занятий, Маша. На балансе 8."
    assert "Сейчас на балансе" not in confirmed.answer
    assert "Станет" not in confirmed.answer
    assert ("add_sessions", {"athlete": "Маша", "count": 8, "confirm": True}) in tools.calls
    assert tools.calls[-1] == ("get_session_balance", {"athlete": "Маша"})


@pytest.mark.asyncio
async def test_no_cancels_pending_write() -> None:
    tools = FakeTools()
    agent = CoachChatAgent(tools, llm=FakeLlm())  # type: ignore[arg-type]
    turn = await agent.run(
        SimpleNamespace(id="coach"),  # type: ignore[arg-type]
        [LlmMessage(role="user", content="нет")],
        {
            "tool": "add_sessions",
            "arguments": {"athlete": "Маша", "count": 8},
            "preview": "Начислить",
        },
    )
    assert turn.answer == "Не стал менять."
    assert turn.pending_action is None
    assert tools.calls == []


def test_choices_from_numbered_answer() -> None:
    choices = choices_from_answer("Кого имеешь в виду?\n1. Маша С.\n2. Маша К.")
    assert [item["label"] for item in choices] == ["Маша С.", "Маша К."]
    assert choices_from_answer("На этой неделе заняты три слота.") == []
    assert (
        choices_from_answer(
            "Как начислить?\n1. Нижнее меню → «Атлеты».\n2. Нажать на круг с числом рядом с именем."
        )
        == []
    )
    assert [
        item["label"]
        for item in choices_from_athlete_question(
            "Уточните, у кого убрать 5 занятий с баланса — у Alex или у Tatyana?",
            ["Alex", "Tatyana", "Маша С."],
        )
    ] == ["Alex", "Tatyana"]
    assert [item["label"] for item in choices_from_workout_goal("Собрать вид или ленту?")] == [
        "Вид для календаря",
        "Лента для плеера",
        "Вид и лента",
    ]
    assert "draft_workout_type" in COACH_CHAT_SYSTEM_PROMPT
    assert "list_tape_targets" in COACH_CHAT_SYSTEM_PROMPT
    assert [item["label"] for item in choices_from_effort_question("С какой интенсивностью прошла тренировка?")] == [
        "Средне",
        "Интенсивно",
        "Почти на максимум",
        "Максимум",
    ]


@pytest.mark.asyncio
async def test_success_answer_rereads_balance() -> None:
    tools = FakeTools()
    agent = CoachChatAgent(tools, llm=FakeLlm())  # type: ignore[arg-type]
    answer = await agent._success_answer(
        {
            "tool": "remove_sessions",
            "arguments": {"athlete": "Маша", "count": 5},
            "preview": "Списать 5 занятий у Маша. Сейчас на балансе 9. Станет 4.",
        },
        {"ok": True, "sessions": {"sessions_balance": 4}},
    )
    assert answer == (
        "Сделано: снял 5 занятий с баланса Маша. Тренировку не засчитывал. На балансе 8."
    )
    assert tools.calls[-1] == ("get_session_balance", {"athlete": "Маша"})


@pytest.mark.asyncio
async def test_completed_slot_reports_intensity() -> None:
    tools = FakeTools()
    agent = CoachChatAgent(tools, llm=FakeLlm())  # type: ignore[arg-type]
    answer = await agent._success_answer(
        {
            "tool": "complete_schedule_slot",
            "arguments": {"athlete": "Маша", "effort": 7},
            "preview": "Отметить тренировку.",
        },
        {"ok": True, "completion": {"sessions_balance": 3, "effort": 7}},
    )
    assert answer == (
        "Сделано: отметил тренировку Маша прошедшей, интенсивность интенсивно. На балансе 8."
    )


@pytest.mark.asyncio
async def test_created_workout_type_reports_met_and_next_step() -> None:
    agent = CoachChatAgent(FakeTools(), llm=FakeLlm())  # type: ignore[arg-type]
    answer, choices = await agent._success_turn(
        {
            "tool": "create_workout_type",
            "arguments": {"name": "Утро", "text": "бег 20 мин"},
            "preview": "Создать вид «Утро». Средний MET 8, 20 мин.",
        },
        {
            "ok": True,
            "workout": {"name": "Утро", "average_met": 8.0, "total_duration_min": 20},
        },
    )
    assert answer == (
        "Сделано: вид «Утро», MET 8.0, 20 мин. Поставить его в расписание или сразу собрать ленту?"
    )
    assert [item["value"] for item in choices] == [
        "Поставить в расписание",
        "Собрать ленту",
        "Пока всё",
    ]


@pytest.mark.asyncio
async def test_offer_choices_returns_buttons() -> None:
    class ChoiceLlm:
        def is_configured(self) -> bool:
            return True

        async def complete_chat(self, messages, tools=None, **kwargs) -> LlmChatResult:
            _ = messages, kwargs
            names = {item.name for item in tools or []}
            assert "offer_choices" in names
            return LlmChatResult(
                tool_calls=[
                    LlmToolCall(
                        id="choice-1",
                        name="offer_choices",
                        arguments={
                            "question": "Какую Машу имеешь в виду?",
                            "options": ["Маша С.", "Маша К."],
                        },
                    )
                ]
            )

    agent = CoachChatAgent(FakeTools(), llm=ChoiceLlm())  # type: ignore[arg-type]
    turn = await agent.run(
        SimpleNamespace(id="coach"),  # type: ignore[arg-type]
        [LlmMessage(role="user", content="начисли Маше 8")],
        None,
    )
    assert turn.answer == "Какую Машу имеешь в виду?"
    assert [item["label"] for item in turn.choices] == ["Маша С.", "Маша К."]
    assert turn.pending_action is None
    assert agent.last_tool_trace == [{"name": "offer_choices", "ok": True}]


@pytest.mark.asyncio
async def test_app_guide_is_sent_to_the_model() -> None:
    seen: list[str] = []

    class GuideLlm:
        def is_configured(self) -> bool:
            return True

        async def complete_chat(self, messages, tools=None, **kwargs) -> LlmChatResult:
            _ = tools, kwargs
            seen.extend(item.content for item in messages if item.role == "system")
            return LlmChatResult(content="Приглашение лежит в Настройках.")

    agent = CoachChatAgent(FakeTools(), llm=GuideLlm())  # type: ignore[arg-type]
    turn = await agent.run(
        SimpleNamespace(id="coach"),  # type: ignore[arg-type]
        [LlmMessage(role="user", content="где пригласить атлета?")],
        None,
    )
    assert turn.answer == "Приглашение лежит в Настройках."
    assert any(COACH_APP_GUIDE in text for text in seen)
    assert "Пригласить атлета" in COACH_APP_GUIDE
