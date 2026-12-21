from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.database import async_session_factory, engine
from app.models.coach_assistant_log import CoachAssistantLog
from app.models.user import CoachProfile
from app.services.coach_assistant_log import (
    ASSISTANT_TEXT_LIMIT,
    CoachAssistantLogService,
    clip_text,
    compact_tools,
    turn_outcome,
)
from app.services.coach_chat_agent import CoachChatTurn


def test_clip_and_compact_tools() -> None:
    assert clip_text("  бег   20 мин  ", 40) == "бег 20 мин"
    assert clip_text("а" * 10, 6).endswith("…")
    tools = compact_tools(
        [
            {"name": "draft_workout_type", "ok": True},
            {"name": "create_workout_type", "ok": True, "needs_confirm": True},
            {"name": "list_tape_targets", "ok": False, "error": "нет атлета"},
            {"name": ""},
        ]
    )
    assert tools[1]["needs_confirm"] is True
    assert tools[2]["error"] == "нет атлета"


def test_turn_outcome() -> None:
    assert turn_outcome("да", CoachChatTurn("Сделано: вид готов.", None), None) == "confirmed"
    assert turn_outcome("нет", CoachChatTurn("Не стал менять.", None), None) == "cancelled"
    preview = CoachChatTurn("превью", {"tool": "create_workout_type"}, [{"label": "Да"}])
    assert turn_outcome("создай", preview, None) == "preview"
    choices = CoachChatTurn("Что собрать?", None, [{"label": "Вид"}])
    assert turn_outcome("создай", choices, None) == "choices"
    assert turn_outcome("привет", None, "AI не настроен") == "error"
    assert ASSISTANT_TEXT_LIMIT < 2000


@pytest.mark.asyncio
async def test_log_cleanup_and_stats() -> None:
    await engine.dispose()
    async with async_session_factory() as db:
        coach = (await db.execute(select(CoachProfile).limit(1))).scalar_one_or_none()
        if coach is None:
            pytest.skip("Database not available")
        service = CoachAssistantLogService(db)
        marker = f"log-test-{uuid4()}"
        old = CoachAssistantLog(
            coach_id=coach.id,
            outcome="answered",
            user_text=marker,
            assistant_text="старый ответ",
        )
        db.add(old)
        await db.flush()
        old.created_at = datetime.now(UTC) - timedelta(days=40)
        await db.flush()

        turn = CoachChatTurn(
            "Что собрать?",
            None,
            [{"id": "1", "label": "Вид для календаря", "value": "Вид для календаря"}],
        )
        await service.record_turn(
            coach,
            thread_id=None,
            user_text=marker,
            turn=turn,
            tools=[{"name": "offer_choices", "ok": True}],
        )
        await db.commit()

        listed = await service.list_logs(coach, days=7, query=marker)
        assert len(listed["logs"]) == 1
        assert listed["logs"][0]["outcome"] == "choices"
        assert listed["logs"][0]["choices"] == ["Вид для календаря"]

        stats = await service.stats(coach, days=7)
        assert stats["turns"] >= 1
        assert stats["outcomes"].get("choices", 0) >= 1

        leftover = (
            await db.execute(
                select(CoachAssistantLog).where(CoachAssistantLog.user_text == marker)
            )
        ).scalars().all()
        assert len(leftover) == 1
        await db.execute(
            CoachAssistantLog.__table__.delete().where(CoachAssistantLog.user_text == marker)
        )
        await db.commit()
