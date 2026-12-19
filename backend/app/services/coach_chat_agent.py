"""Coach assistant agent: DeepSeek tool loop with confirm-before-write."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.models.user import CoachProfile
from app.services.coach_app_guide import COACH_APP_GUIDE
from app.services.coach_assistant_tools import WRITE_TOOLS, CoachAssistantTools
from app.services.deepseek_chat import DeepSeekChatClient, DeepSeekChatError
from app.services.llm_chat import LlmMessage, LlmToolSpec

logger = logging.getLogger(__name__)

DEFAULT_MAX_TOOL_ITERATIONS = 5

COACH_CHAT_SYSTEM_PROMPT = (
    "Ты помощник одного тренера sport-app. Отвечай по-русски, коротко, по фактам. "
    "Видишь только его клиентов. Время пиши как ЧЧ:ММ. day_of_week: 0 — понедельник. "
    "«Кто на этой неделе» — get_week_schedule. «Начисли 8» — add_sessions. "
    "«Убери 5 с баланса» — remove_sessions: баланс меньше, тренировка не засчитывается. "
    "«Отметь занятие выполненным» — complete_session: баланс минус 1 и тренировка в отчёте. "
    "Если неясно, снять с баланса или засчитать тренировку, спроси кнопками. "
    "«Перенеси» — сначала неделя, потом move_week_slot, не шаблон. "
    "«Собери ленту и повесь на слот» — create_guided_workout с activity этого слота. "
    "Если слота ещё нет — set_week_slot. Если слот уже стоит, расписание не меняй. "
    "Лента тренировки и вид в расписании — разные вещи. Калории считает вид, не лента. "
    "Баланс — оставшиеся занятия, не деньги. "
    "Отмена одной даты — cancel_week_slot. clear_template_slot снимает постоянный слот шаблона. "
    "Запись никогда не подтверждай сам: инструменты без confirm возвращают превью. "
    "Не выдумывай вес, повторы и чужих атлетов. Если имя неоднозначно — уточни. "
    "Если нужно выбрать вариант, вызови offer_choices с короткими подписями. "
    "Не спрашивай выбор и подтверждение обычным текстом: кнопки появляются только из offer_choices "
    "или из превью записи. "
    "Тренер может нажать кнопку или написать свой ответ. "
    "Лента: если тренер написал время, блок interval с work_sec. "
    "open только когда времени нет. Отдых обязателен. "
    "Если отдыха нет в тексте, не записывай ленту и спроси, сколько ставить таймер отдыха. "
    "После ответа допиши отдых в source_text. "
    "Сначала пойми, чего хочет тренер: узнать данные, сделать действие или понять, как это сделать в приложении. "
    "Если цель неясна, задай один короткий вопрос и предложи варианты. "
    "Если спрашивает, как пользоваться кабинетом, разжуй по шагам: какой раздел, какая кнопка, что получится. "
    "Если то же действие ты умеешь сделать сам, в конце предложи сделать это за него. "
    "Не обещай того, чего нет среди инструментов: ссылку и QR приглашения тренер берёт сам в настройках. "
    "Не проси тренера вызывать инструменты."
)

CONFIRM_CHOICES = (
    {"id": "yes", "label": "Да", "value": "да"},
    {"id": "no", "label": "Нет", "value": "нет"},
)

BALANCE_WRITE_TOOLS = frozenset(
    {
        "add_sessions",
        "remove_sessions",
        "complete_session",
        "complete_schedule_slot",
    }
)

OFFER_CHOICES_SPEC = LlmToolSpec(
    name="offer_choices",
    description=(
        "Спросить тренера и дать варианты кнопками. "
        "Вызывай, когда нужно выбрать клиента, слот, ленту или другой вариант. "
        "Тренер всё равно может написать свой ответ."
    ),
    parameters={
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "Короткий вопрос тренеру"},
            "options": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 2,
                "maxItems": 6,
                "description": "Варианты ответа, 2–6 штук",
            },
        },
        "required": ["question", "options"],
        "additionalProperties": False,
    },
)

_CHOICE_LINE = re.compile(r"^\s*(?:\d{1,2}|[A-Da-dА-Га-г])[.)]\s+(.+?)\s*$")

_YES = {
    "да",
    "давай",
    "подтверждаю",
    "подтверди",
    "ок",
    "ok",
    "yes",
    "ага",
    "угу",
    "делай",
    "выполняй",
}
_NO = {
    "нет",
    "не надо",
    "не нужно",
    "отмена",
    "отмени",
    "не подтверждаю",
    "no",
    "стоп",
}


class CoachChatAgentError(RuntimeError):
    pass


def classify_confirmation(text: str) -> str | None:
    cleaned = re.sub(r"[.!?]+$", "", text.strip().casefold())
    cleaned = re.sub(r"\s+", " ", cleaned)
    if cleaned in _YES:
        return "yes"
    if cleaned in _NO:
        return "no"
    if cleaned.startswith("да,") or cleaned.startswith("да "):
        return "yes"
    if cleaned.startswith("нет,") or cleaned.startswith("нет "):
        return "no"
    return None


class CoachChatTurn:
    def __init__(
        self,
        answer: str,
        pending_action: dict[str, Any] | None,
        choices: list[dict[str, str]] | None = None,
    ) -> None:
        self.answer = answer
        self.pending_action = pending_action
        self.choices = choices or []


class CoachChatAgent:
    def __init__(
        self,
        tools: CoachAssistantTools,
        llm: DeepSeekChatClient | None = None,
        *,
        max_tool_iterations: int = DEFAULT_MAX_TOOL_ITERATIONS,
    ) -> None:
        self.tools = tools
        self.llm = llm or DeepSeekChatClient()
        self.max_tool_iterations = max_tool_iterations

    async def run(
        self,
        profile: CoachProfile,
        history: list[LlmMessage],
        pending_action: dict[str, Any] | None,
    ) -> CoachChatTurn:
        _ = profile
        last_user = next((item.content for item in reversed(history) if item.role == "user"), "")
        decision = classify_confirmation(last_user)
        if pending_action and decision == "yes":
            return await self._execute_pending(pending_action)
        if pending_action and decision == "no":
            return CoachChatTurn("Не стал менять.", None)

        if not self.llm.is_configured():
            raise CoachChatAgentError("AI не настроен: задайте DEEPSEEK_API_KEY")

        baseline, athlete_names = await self._load_baseline()
        messages: list[LlmMessage] = [
            LlmMessage(role="system", content=COACH_CHAT_SYSTEM_PROMPT),
            LlmMessage(role="system", content=COACH_APP_GUIDE),
            LlmMessage(role="system", content=f"CONTEXT уже загружен:\n{baseline}"),
            *history,
        ]
        specs = [*self.tools.specs(), OFFER_CHOICES_SPEC]
        known = {item.name for item in specs}

        for _ in range(self.max_tool_iterations):
            try:
                result = await self.llm.complete_chat(
                    messages,
                    specs,
                    known_tool_names=known,
                )
            except DeepSeekChatError as exc:
                raise CoachChatAgentError(str(exc)) from exc

            if result.tool_calls:
                messages.append(
                    LlmMessage(
                        role="assistant",
                        content=result.content or "",
                        tool_calls=result.tool_calls,
                    )
                )
                for call in result.tool_calls:
                    if call.name == "offer_choices":
                        offered = _choices_from_offer(call.arguments)
                        if offered is None:
                            messages.append(
                                LlmMessage(
                                    role="tool",
                                    content=json.dumps(
                                        {"ok": False, "error": "Нужны вопрос и 2–6 вариантов"},
                                        ensure_ascii=False,
                                    ),
                                    tool_call_id=call.id,
                                    name=call.name,
                                )
                            )
                            continue
                        question, choices = offered
                        return CoachChatTurn(question, None, choices)
                    args = dict(call.arguments)
                    args.pop("confirm", None)
                    payload = await self.tools.call(call.name, args)
                    messages.append(
                        LlmMessage(
                            role="tool",
                            content=json.dumps(payload, ensure_ascii=False),
                            tool_call_id=call.id,
                            name=call.name,
                        )
                    )
                    if payload.get("needs_confirm"):
                        preview = str(payload.get("preview") or "Подтвердите запись.")
                        pending = {
                            "tool": payload.get("tool") or call.name,
                            "arguments": payload.get("arguments") or args,
                            "preview": preview,
                        }
                        return CoachChatTurn(
                            (
                                f"{preview}\n\n"
                                "Напишите «да», чтобы выполнить, или «нет», чтобы отменить."
                            ),
                            pending,
                            list(CONFIRM_CHOICES),
                        )
                continue

            answer = (result.content or "").strip()
            if answer:
                return CoachChatTurn(answer, None, choices_for_answer(answer, athlete_names))
            raise CoachChatAgentError("Пустой ответ ассистента")

        try:
            result = await self.llm.complete_chat(messages, tools=[], known_tool_names=known)
        except DeepSeekChatError as exc:
            raise CoachChatAgentError(str(exc)) from exc
        answer = (result.content or "").strip()
        if not answer:
            raise CoachChatAgentError("Ассистент не завершил ответ после вызова инструментов")
        return CoachChatTurn(answer, None, choices_for_answer(answer, athlete_names))

    async def _execute_pending(self, pending: dict[str, Any]) -> CoachChatTurn:
        name = str(pending.get("tool") or "")
        if name not in WRITE_TOOLS:
            return CoachChatTurn("Нечего подтверждать.", None)
        arguments = dict(pending.get("arguments") or {})
        arguments["confirm"] = True
        result = await self.tools.call(name, arguments)
        if not result.get("ok"):
            error = result.get("error") or "Запись не выполнена"
            return CoachChatTurn(str(error), None)
        return CoachChatTurn(await self._success_answer(pending, result), None)

    async def _success_answer(self, pending: dict[str, Any], result: dict[str, Any]) -> str:
        tool = str(pending.get("tool") or "")
        arguments = dict(pending.get("arguments") or {})
        preview = str(pending.get("preview") or "запись выполнена.")
        if tool not in BALANCE_WRITE_TOOLS:
            return f"Сделано: {preview}"
        checked = await self._checked_balance(arguments, result)
        if checked is None:
            return "Сделано: запись выполнена. Баланс после записи проверить не удалось."
        name, balance = checked
        if tool == "remove_sessions":
            count = _sessions_phrase(arguments.get("count"))
            return (
                f"Сделано: снял {count} с баланса {name}. "
                f"Тренировку не засчитывал. На балансе {balance}."
            )
        return f"Сделано: {_done_action(tool, arguments)}, {name}. На балансе {balance}."

    async def _checked_balance(
        self,
        arguments: dict[str, Any],
        result: dict[str, Any],
    ) -> tuple[str, int] | None:
        query = str(arguments.get("athlete") or "").strip()
        if query:
            payload = await self.tools.call("get_session_balance", {"athlete": query})
            balance = payload.get("sessions_balance")
            if payload.get("ok") and isinstance(balance, int):
                name = str(payload.get("display_name") or query).strip().rstrip(".")
                return name or query, balance
        balance = _balance_from_result(result)
        if isinstance(balance, int):
            return (query.rstrip(".") or "клиент"), balance
        return None

    async def _load_baseline(self) -> tuple[str, list[str]]:
        athletes = await self.tools.call("list_athletes", {})
        week = await self.tools.call("get_week_schedule", {})
        names: list[str] = []
        rows = athletes.get("athletes") if isinstance(athletes, dict) else None
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict):
                    name = str(row.get("display_name") or "").strip()
                    if name:
                        names.append(name)
        return json.dumps({"athletes": athletes, "week": week}, ensure_ascii=False), names


def _choices_from_offer(arguments: dict[str, Any]) -> tuple[str, list[dict[str, str]]] | None:
    question = str(arguments.get("question") or "").strip()
    raw_options = arguments.get("options")
    if not question or not isinstance(raw_options, list):
        return None
    options: list[str] = []
    for item in raw_options:
        label = str(item).strip()
        if label and label not in options:
            options.append(label)
    if len(options) < 2 or len(options) > 6:
        return None
    choices = [
        {"id": str(index), "label": label, "value": label}
        for index, label in enumerate(options, start=1)
    ]
    return question, choices


def choices_from_answer(text: str) -> list[dict[str, str]]:
    found: list[str] = []
    for line in text.splitlines():
        match = _CHOICE_LINE.match(line)
        if not match:
            continue
        label = match.group(1).strip()
        if label and label not in found:
            found.append(label)
    if len(found) < 2 or any(len(label) > 40 or "→" in label for label in found):
        return []
    return [
        {"id": str(index), "label": label, "value": label}
        for index, label in enumerate(found, start=1)
    ]


def choices_from_athlete_question(text: str, athlete_names: list[str]) -> list[dict[str, str]]:
    if "?" not in text:
        return []
    folded = text.casefold()
    if " или " not in folded and "у кого" not in folded:
        return []
    found: list[str] = []
    for name in athlete_names:
        clean = name.strip()
        if len(clean) < 2 or clean in found:
            continue
        if clean.casefold() in folded:
            found.append(clean)
    if len(found) < 2 or len(found) > 6:
        return []
    return [
        {"id": str(index), "label": name, "value": name}
        for index, name in enumerate(found, start=1)
    ]


def choices_for_answer(text: str, athlete_names: list[str]) -> list[dict[str, str]]:
    return choices_from_answer(text) or choices_from_athlete_question(text, athlete_names)


def _balance_from_result(result: dict[str, Any]) -> int | None:
    balance = result.get("sessions_balance")
    sessions = result.get("sessions")
    if balance is None and isinstance(sessions, dict):
        balance = sessions.get("sessions_balance")
    completion = result.get("completion")
    if balance is None and isinstance(completion, dict):
        balance = completion.get("sessions_balance")
    return balance if isinstance(balance, int) else None


def _done_action(tool: str, arguments: dict[str, Any]) -> str:
    count = arguments.get("count")
    if tool == "add_sessions":
        return f"начислил {_sessions_phrase(count)}"
    if tool == "complete_session":
        return "отметил занятие выполненным"
    return "засчитал занятие"


def _sessions_phrase(count: object) -> str:
    try:
        value = abs(int(count))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return "занятия"
    mod10 = value % 10
    mod100 = value % 100
    if mod10 == 1 and mod100 != 11:
        word = "занятие"
    elif mod10 in {2, 3, 4} and mod100 not in {12, 13, 14}:
        word = "занятия"
    else:
        word = "занятий"
    return f"{value} {word}"
