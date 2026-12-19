"""Turn a coach's free-text session into a playable guided tape.

The first model reply is checked against the guided schema. If it fails, the
same model gets the error once and either returns a fixed JSON or a plain
Russian explanation. The coach never sees parser internals.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Protocol

from fastapi import HTTPException, status

from app.core.config import settings
from app.schemas.guided_workout import (
    GuidedBlock,
    GuidedDraftChatRequest,
    GuidedDraftChatResponse,
    GuidedWorkoutDraftFromTextRequest,
    GuidedWorkoutDraftResponse,
    GuidedWorkoutValidationError,
    normalize_guided_workout,
)
from app.services.guided_tape_rules import duration_problems, rest_problems
from app.services.yandex_foundation import YandexFoundationClient, YandexFoundationError

logger = logging.getLogger(__name__)

GUIDED_MAX_TOKENS = 6000

UNAVAILABLE = "Разбор текста сейчас недоступен. Попробуйте чуть позже."
GENERIC_FAIL = (
    "Не получилось собрать тренировку. Проверьте, что в тексте есть упражнения, "
    "и если есть время или отдых — напишите их явно. Потом попробуйте ещё раз."
)

SYSTEM_PROMPT = """Ты собираешь тренировку для приложения. Тренер пишет обычным текстом.
Ответь одним JSON-объектом и больше ничем: без markdown, без пояснений.

Формат:
{
  "title": "короткое название",
  "blocks": [ ... ]
}

Блоки, только эти kind:
1) interval — работа по таймеру.
   kind, title, cue, work_sec, rest_sec, rounds.
   rounds — список {"cue": "..."} и при необходимости "midpoint_cue".
   Один раунд, если тренер не разбил подход на части.
2) sets — силовая. Атлет сам отмечает подход.
   kind, title, cue, rest_sec, sets: [{"reps": 10, "load_kg": 20, "note": "..."}].
   load_kg и note только если тренер их написал. Не выдумывай вес.
3) open — без таймера, пока атлет не скажет «готово».
   kind, title, cue, rest_sec.

Правила:
- cue и title — формулировка тренера целиком, не сокращай смысл. Максимум 200 символов.
  Если фраза длиннее, оставь полный смысл в пределах лимита, не выкидывай упражнение.
- work_sec и rest_sec — целые секунды. 2 минуты = 120, 1.5 минуты = 90.
- Если тренер написал время, блок interval с work_sec. open только когда времени нет.
- Отдых обязателен. Если его нет в тексте, не подставляй сам: верни
  {"problem": "В тексте нет отдыха. Сколько ставить таймер отдыха?"}.
  Если отдых написан — бери его. Последний блок может быть без отдыха после себя,
  но между раундами одного блока отдых нужен.
- Не добавляй упражнения, которых нет в тексте.
- Не больше 40 блоков, 30 раундов в интервале, 20 подходов.
- Если из текста нельзя собрать тренировку, верни {"problem": "коротко по-русски, что не хватает"}.
"""

CHAT_SYSTEM = """Ты помогаешь тренеру собрать тренировку для приложения. Отвечай одним JSON.

Если не хватает важного — сколько длится работа, это таймер или подходы, сколько раундов —
спроси коротко по-русски:
{"ask": "вопрос тренеру"}
Спрашивай только то, без чего нельзя собрать блок. Отдых обязателен: если тренер его
не написал, спроси «Сколько ставить таймер отдыха?». Не подставляй отдых сам.
Один вопрос за раз, можно два коротких.

Если данных хватает, верни тренировку:
{"title": "название", "blocks": [ ... ]}

Блоки:
1) interval — таймер. kind, title, cue, work_sec, rest_sec, rounds.
   rounds: [{"cue": "..."}] и при необходимости midpoint_cue.
2) sets — силовая, атлет отмечает подход сам. kind, title, cue, rest_sec,
   sets: [{"reps": 10, "load_kg": 20, "note": "..."}].
   Вес только если тренер его написал.
3) open — без таймера, пока атлет не скажет «готово». kind, title, cue, rest_sec.

Правила:
- cue и title — слова тренера целиком, не сокращай смысл. Максимум 200 символов.
- work_sec и rest_sec в секундах. 2 минуты = 120.
- Если тренер написал время, блок interval с work_sec. open только когда времени нет.
- Не выдумывай упражнения, вес и отдых.
- Не больше 40 блоков, 30 раундов, 20 подходов.
- Если тренер уже ответил на вопрос, не спрашивай то же снова.
"""

REPAIR_SYSTEM = """Ты чинишь JSON тренировки для приложения.
Тебе дают текст тренера, прошлый ответ модели и ошибку проверки.
Если можешь исправить — верни полный JSON того же формата, что просили в первый раз:
{"title": "...", "blocks": [ ... ]}.
Если текст нельзя превратить в тренировку — верни
{"problem": "коротко по-русски, что не так и что тренеру дописать"}.
Пиши только JSON. Не сокращай фразы тренера и не выдумывай вес, упражнения или отдых.
Если в тексте есть время, блок должен быть interval с work_sec.
"""


class GuidedCompleter(Protocol):
    def is_configured(self) -> bool: ...

    async def complete(
        self,
        *,
        system: str,
        user: str,
        temperature: float = 0.1,
        max_tokens: int = 1500,
        model: str | None = None,
    ) -> str: ...


def extract_json_object(raw: str) -> dict[str, Any]:
    text = raw.strip()
    text = re.sub(r"```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = text.replace("```", "").strip()
    start = text.find("{")
    if start < 0:
        raise ValueError("В ответе нет объекта тренировки")
    try:
        data, _end = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError as exc:
        raise ValueError("Ответ модели оборвался или это не JSON") from exc
    if not isinstance(data, dict):
        raise ValueError("Ответ модели должен быть объектом")
    return data


def coach_ask_from_payload(data: dict[str, Any]) -> str | None:
    raw = data.get("ask")
    if not isinstance(raw, str):
        return coach_problem_from_payload(data)
    cleaned = " ".join(raw.split())
    if not cleaned or _looks_technical(cleaned):
        return None
    return cleaned[:400]


def coach_problem_from_payload(data: dict[str, Any]) -> str | None:
    raw = data.get("problem", data.get("error"))
    if not isinstance(raw, str):
        return None
    cleaned = " ".join(raw.split())
    if not cleaned:
        return None
    if _looks_technical(cleaned):
        return None
    return cleaned[:400]


def _looks_technical(text: str) -> bool:
    folded = text.casefold()
    markers = (
        "traceback",
        "pydantic",
        "validationerror",
        "jsondecode",
        "value error",
        "field required",
        "http ",
        "yandexgpt",
    )
    return any(marker in folded for marker in markers)


def draft_from_payload(
    data: dict[str, Any],
    *,
    source_text: str,
    title_hint: str | None,
) -> GuidedWorkoutDraftResponse:
    problem = coach_problem_from_payload(data)
    if problem and "blocks" not in data:
        raise GuidedWorkoutValidationError(problem)

    blocks = data.get("blocks")
    if not isinstance(blocks, list):
        raise GuidedWorkoutValidationError("В ответе нет списка блоков")

    title = (title_hint or "").strip() or str(data.get("title") or "").strip() or "Тренировка"
    cleaned, text, stored = normalize_guided_workout(title, source_text, blocks)
    parsed_blocks = [GuidedBlock.model_validate(block) for block in stored]
    return GuidedWorkoutDraftResponse(
        title=cleaned,
        source_text=text or source_text.strip(),
        blocks=parsed_blocks,
        warnings=_warnings(source_text, parsed_blocks),
    )


def _warnings(source_text: str, blocks: list[GuidedBlock]) -> list[str]:
    warnings: list[str] = []
    if any(len(block.cue) >= 200 or len(block.title) >= 200 for block in blocks):
        warnings.append("Одна из фраз упёрлась в лимит длины. Проверьте, что смысл на месте.")
    return warnings


def interpret_model_reply(
    raw: str,
    *,
    source_text: str,
    title_hint: str | None,
) -> tuple[GuidedWorkoutDraftResponse | None, str | None, str]:
    """Return draft, a coach problem, or an internal error string."""
    try:
        data = extract_json_object(raw)
    except ValueError as exc:
        return None, None, str(exc)

    problem = coach_problem_from_payload(data)
    if problem and not isinstance(data.get("blocks"), list):
        return None, problem, problem

    try:
        draft = draft_from_payload(data, source_text=source_text, title_hint=title_hint)
    except GuidedWorkoutValidationError as exc:
        return None, None, str(exc)
    return draft, None, ""


class GuidedDraftFromTextService:
    def __init__(self, client: GuidedCompleter | None = None):
        self.client = client or YandexFoundationClient()

    async def draft(self, data: GuidedWorkoutDraftFromTextRequest) -> GuidedWorkoutDraftResponse:
        if not self.client.is_configured():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=UNAVAILABLE,
            )

        source = data.text.strip()
        title_hint = (data.title or "").strip() or None
        try:
            raw = await self._complete(SYSTEM_PROMPT, self._user_prompt(source, title_hint))
        except YandexFoundationError:
            logger.warning("Guided draft model call failed", exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=UNAVAILABLE,
            ) from None

        draft, problem, error = interpret_model_reply(
            raw, source_text=source, title_hint=title_hint
        )
        if draft is not None:
            try:
                return self._checked_draft(draft, source)
            except GuidedWorkoutValidationError as exc:
                error = str(exc)
                draft = None
        if problem:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=problem)

        repaired = await self._repair(source, title_hint, raw, error)
        if repaired is not None:
            repaired.repaired = True
            return repaired
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=GENERIC_FAIL)

    async def chat(self, data: GuidedDraftChatRequest) -> GuidedDraftChatResponse:
        if not self.client.is_configured():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=UNAVAILABLE,
            )
        source = _coach_source(data)
        if len(source) < 8:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Опишите тренировку текстом.",
            )
        title_hint = (data.title or "").strip() or None
        try:
            raw = await self._complete(CHAT_SYSTEM, _chat_prompt(data, title_hint))
        except YandexFoundationError:
            logger.warning("Guided draft chat failed", exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=UNAVAILABLE,
            ) from None

        parsed = interpret_chat_reply(raw, source_text=source, title_hint=title_hint)
        if parsed is not None:
            try:
                return self._checked_chat(parsed, source)
            except GuidedWorkoutValidationError:
                parsed = None

        repaired = await self._repair_chat(data, source, title_hint, raw)
        if repaired is not None:
            if repaired.draft is not None:
                repaired.draft.repaired = True
            return repaired
        return GuidedDraftChatResponse(status="ask", message=GENERIC_FAIL)

    async def _repair_chat(
        self,
        data: GuidedDraftChatRequest,
        source: str,
        title_hint: str | None,
        previous: str,
    ) -> GuidedDraftChatResponse | None:
        prompt = (
            f"{_chat_prompt(data, title_hint)}\n\n"
            f"Прошлый ответ модели:\n{previous[:6000]}\n\n"
            "Прошлый ответ не удалось принять. Если не хватает данных — верни "
            '{"ask": "вопрос"}. Если можешь собрать тренировку — верни JSON с blocks.'
        )
        try:
            raw = await self._complete(CHAT_SYSTEM, prompt)
        except YandexFoundationError:
            logger.warning("Guided draft chat repair failed", exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=UNAVAILABLE,
            ) from None
        repaired = interpret_chat_reply(raw, source_text=source, title_hint=title_hint)
        if repaired is None:
            return None
        try:
            return self._checked_chat(repaired, source)
        except GuidedWorkoutValidationError as exc:
            return GuidedDraftChatResponse(status="ask", message=str(exc))

    def _checked_draft(self, draft: GuidedWorkoutDraftResponse, source: str) -> GuidedWorkoutDraftResponse:
        problems = duration_problems(source, draft.blocks)
        if problems:
            raise GuidedWorkoutValidationError(problems[0])
        rest = rest_problems(source, draft.blocks)
        if rest:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=rest[0])
        return draft

    def _checked_chat(
        self, reply: GuidedDraftChatResponse, source: str
    ) -> GuidedDraftChatResponse:
        if reply.draft is None:
            return reply
        problems = duration_problems(source, reply.draft.blocks)
        if problems:
            raise GuidedWorkoutValidationError(problems[0])
        rest = rest_problems(source, reply.draft.blocks)
        if rest:
            return GuidedDraftChatResponse(status="ask", message=rest[0])
        return reply

    async def _repair(
        self,
        source: str,
        title_hint: str | None,
        previous: str,
        error: str,
    ) -> GuidedWorkoutDraftResponse | None:
        prompt = (
            f"Текст тренера:\n{source}\n\n"
            f"Название, если тренер его дал: {title_hint or 'нет'}\n\n"
            f"Прошлый ответ модели:\n{previous[:6000]}\n\n"
            f"Ошибка проверки:\n{error}\n"
        )
        try:
            raw = await self._complete(REPAIR_SYSTEM, prompt)
        except YandexFoundationError:
            logger.warning("Guided draft repair call failed", exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=UNAVAILABLE,
            ) from None

        draft, problem, _error = interpret_model_reply(
            raw, source_text=source, title_hint=title_hint
        )
        if draft is not None:
            try:
                return self._checked_draft(draft, source)
            except GuidedWorkoutValidationError:
                return None
        if problem:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=problem)
        return None

    async def _complete(self, system: str, user: str) -> str:
        return await self.client.complete(
            system=system,
            user=user,
            temperature=0.1,
            max_tokens=GUIDED_MAX_TOKENS,
            model=settings.yandex_gpt_guided_model or settings.yandex_gpt_model,
        )

    @staticmethod
    def _user_prompt(source: str, title_hint: str | None) -> str:
        lines = [f"Текст тренера:\n{source}"]
        if title_hint:
            lines.append(f"Название тренировки: {title_hint}")
        lines.append("Собери JSON.")
        return "\n\n".join(lines)


def _coach_source(data: GuidedDraftChatRequest) -> str:
    parts = [
        item.text.strip()
        for item in data.messages
        if item.role == "user" and item.text.strip()
    ]
    return "\n".join(parts)


def _chat_prompt(data: GuidedDraftChatRequest, title_hint: str | None) -> str:
    lines = ["Диалог с тренером:"]
    for item in data.messages:
        who = "Тренер" if item.role == "user" else "Ты"
        lines.append(f"{who}: {item.text.strip()}")
    if title_hint:
        lines.append(f"Название, если тренер его дал: {title_hint}")
    lines.append("Ответь JSON: либо ask, либо тренировка с blocks.")
    return "\n".join(lines)


def interpret_chat_reply(
    raw: str,
    *,
    source_text: str,
    title_hint: str | None,
) -> GuidedDraftChatResponse | None:
    try:
        data = extract_json_object(raw)
    except ValueError:
        plain = " ".join(raw.split())
        if plain and not _looks_technical(plain) and "{" not in raw:
            return GuidedDraftChatResponse(status="ask", message=plain[:400])
        return None

    if isinstance(data.get("blocks"), list):
        try:
            draft = draft_from_payload(data, source_text=source_text, title_hint=title_hint)
        except GuidedWorkoutValidationError:
            ask = coach_ask_from_payload(data)
            if ask:
                return GuidedDraftChatResponse(status="ask", message=ask)
            return None
        return GuidedDraftChatResponse(status="draft", draft=draft)

    ask = coach_ask_from_payload(data)
    if ask:
        return GuidedDraftChatResponse(status="ask", message=ask)
    return None
