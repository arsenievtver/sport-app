import json

import pytest
from fastapi import HTTPException

from app.schemas.guided_workout import (
    GuidedDraftChatMessage,
    GuidedDraftChatRequest,
    GuidedWorkoutDraftFromTextRequest,
)
from app.services.guided_draft_from_text import (
    GENERIC_FAIL,
    GuidedDraftFromTextService,
    extract_json_object,
    interpret_chat_reply,
    interpret_model_reply,
)
from app.services.yandex_foundation import YandexFoundationError

BOXING_TEXT = "Разминка 10 мин. Мешок 2 раунда по 2 мин, отдых 1 мин."

VALID = {
    "title": "Бокс",
    "blocks": [
        {
            "kind": "interval",
            "title": "Разминка",
            "cue": "Разминка",
            "work_sec": 600,
            "rest_sec": 60,
            "rounds": [{"cue": "Разминка"}],
        },
        {
            "kind": "interval",
            "title": "Мешок",
            "cue": "Мешок",
            "work_sec": 120,
            "rest_sec": 60,
            "rounds": [{"cue": "Мешок"}, {"cue": "Мешок"}],
        },
    ],
}

BROKEN = {
    "title": "Бокс",
    "blocks": [
        {
            "kind": "interval",
            "title": "Мешок",
            "cue": "Мешок",
            "rounds": [{"cue": "Мешок"}],
        }
    ],
}


class FakeModel:
    def __init__(self, replies: list[str], *, configured: bool = True) -> None:
        self.replies = list(replies)
        self.calls: list[dict] = []
        self.configured = configured

    def is_configured(self) -> bool:
        return self.configured

    async def complete(self, **kwargs) -> str:
        self.calls.append(kwargs)
        if not self.replies:
            raise AssertionError("unexpected extra model call")
        reply = self.replies.pop(0)
        if reply == "__fail__":
            raise YandexFoundationError("boom")
        return reply


def test_extract_json_strips_fences() -> None:
    raw = "```json\n" + json.dumps(VALID, ensure_ascii=False) + "\n```"
    assert extract_json_object(raw)["title"] == "Бокс"


def test_interpret_keeps_coach_source_text() -> None:
    draft, problem, error = interpret_model_reply(
        json.dumps(VALID, ensure_ascii=False),
        source_text=BOXING_TEXT,
        title_hint=None,
    )
    assert problem is None
    assert error == ""
    assert draft is not None
    assert draft.source_text == BOXING_TEXT
    assert draft.blocks[1].work_sec == 120


@pytest.mark.asyncio
async def test_valid_draft_does_not_call_model_twice() -> None:
    model = FakeModel([json.dumps(VALID, ensure_ascii=False)])
    draft = await GuidedDraftFromTextService(model).draft(
        GuidedWorkoutDraftFromTextRequest(text=BOXING_TEXT)
    )
    assert draft.title == "Бокс"
    assert draft.repaired is False
    assert len(model.calls) == 1
    assert model.calls[0]["max_tokens"] >= 4000


@pytest.mark.asyncio
async def test_broken_draft_is_repaired_once() -> None:
    model = FakeModel(
        [
            json.dumps(BROKEN, ensure_ascii=False),
            json.dumps(VALID, ensure_ascii=False),
        ]
    )
    draft = await GuidedDraftFromTextService(model).draft(
        GuidedWorkoutDraftFromTextRequest(text=BOXING_TEXT)
    )
    assert draft.repaired is True
    assert len(model.calls) == 2
    assert "Ошибка проверки" in model.calls[1]["user"]
    assert "work_sec" in model.calls[1]["user"]


@pytest.mark.asyncio
async def test_repair_can_explain_in_plain_russian() -> None:
    model = FakeModel(
        [
            "это не json",
            json.dumps(
                {"problem": "Не видно, сколько длится раунд на мешке. Допишите время."},
                ensure_ascii=False,
            ),
        ]
    )
    with pytest.raises(HTTPException) as caught:
        await GuidedDraftFromTextService(model).draft(
            GuidedWorkoutDraftFromTextRequest(text=BOXING_TEXT)
        )
    assert caught.value.status_code == 422
    assert caught.value.detail == "Не видно, сколько длится раунд на мешке. Допишите время."
    assert len(model.calls) == 2


@pytest.mark.asyncio
async def test_second_broken_reply_stays_coach_friendly() -> None:
    model = FakeModel(["{}", json.dumps(BROKEN, ensure_ascii=False)])
    with pytest.raises(HTTPException) as caught:
        await GuidedDraftFromTextService(model).draft(
            GuidedWorkoutDraftFromTextRequest(text=BOXING_TEXT)
        )
    assert caught.value.status_code == 422
    assert caught.value.detail == GENERIC_FAIL
    assert "work_sec" not in str(caught.value.detail)
    assert len(model.calls) == 2


@pytest.mark.asyncio
async def test_first_plain_problem_is_returned_without_repair() -> None:
    model = FakeModel(
        [json.dumps({"problem": "В тексте нет упражнений."}, ensure_ascii=False)]
    )
    with pytest.raises(HTTPException) as caught:
        await GuidedDraftFromTextService(model).draft(
            GuidedWorkoutDraftFromTextRequest(text="просто заметка про зал")
        )
    assert caught.value.detail == "В тексте нет упражнений."
    assert len(model.calls) == 1


@pytest.mark.asyncio
async def test_model_outage_is_not_retried_as_repair() -> None:
    model = FakeModel(["__fail__"])
    with pytest.raises(HTTPException) as caught:
        await GuidedDraftFromTextService(model).draft(
            GuidedWorkoutDraftFromTextRequest(text=BOXING_TEXT)
        )
    assert caught.value.status_code == 503
    assert len(model.calls) == 1


def _chat(text: str = BOXING_TEXT) -> GuidedDraftChatRequest:
    return GuidedDraftChatRequest(messages=[GuidedDraftChatMessage(role="user", text=text)])


def test_chat_plain_question_becomes_ask() -> None:
    reply = interpret_chat_reply(
        "Сколько длится раунд на мешке?",
        source_text=BOXING_TEXT,
        title_hint=None,
    )
    assert reply is not None
    assert reply.status == "ask"
    assert reply.message == "Сколько длится раунд на мешке?"


@pytest.mark.asyncio
async def test_chat_ask_does_not_open_draft() -> None:
    model = FakeModel(
        [json.dumps({"ask": "Сколько длится раунд на мешке?"}, ensure_ascii=False)]
    )
    reply = await GuidedDraftFromTextService(model).chat(_chat("Мешок несколько раундов"))
    assert reply.status == "ask"
    assert reply.message == "Сколько длится раунд на мешке?"
    assert reply.draft is None
    assert len(model.calls) == 1


@pytest.mark.asyncio
async def test_chat_asks_when_rest_is_missing() -> None:
    model = FakeModel([json.dumps(VALID, ensure_ascii=False)])
    reply = await GuidedDraftFromTextService(model).chat(
        _chat("Разминка 10 мин. Мешок 2 раунда по 2 мин.")
    )
    assert reply.status == "ask"
    assert reply.draft is None
    assert reply.message == "В тексте нет отдыха. Сколько ставить таймер отдыха?"
    assert len(model.calls) == 1


@pytest.mark.asyncio
async def test_chat_ready_text_returns_draft() -> None:
    model = FakeModel([json.dumps(VALID, ensure_ascii=False)])
    reply = await GuidedDraftFromTextService(model).chat(_chat())
    assert reply.status == "draft"
    assert reply.draft is not None
    assert reply.draft.title == "Бокс"
    assert reply.draft.source_text == BOXING_TEXT
    assert len(model.calls) == 1


@pytest.mark.asyncio
async def test_chat_broken_reply_is_repaired_once() -> None:
    model = FakeModel(
        [
            json.dumps(BROKEN, ensure_ascii=False),
            json.dumps(VALID, ensure_ascii=False),
        ]
    )
    reply = await GuidedDraftFromTextService(model).chat(_chat())
    assert reply.status == "draft"
    assert reply.draft is not None
    assert reply.draft.repaired is True
    assert len(model.calls) == 2


@pytest.mark.asyncio
async def test_chat_second_failure_asks_coach_plainly() -> None:
    model = FakeModel(["{}", "тоже не json {{{"])
    reply = await GuidedDraftFromTextService(model).chat(_chat())
    assert reply.status == "ask"
    assert reply.message == GENERIC_FAIL
    assert "work_sec" not in (reply.message or "")
    assert len(model.calls) == 2
