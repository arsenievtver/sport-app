"""Coach assistant agent: DeepSeek tool loop with confirm-before-write."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.models.user import CoachProfile
from app.services.coach_app_guide import COACH_APP_GUIDE
from app.services.coach_assistant_tools import WRITE_TOOLS, CoachAssistantTools, effort_label
from app.services.deepseek_chat import DeepSeekChatClient, DeepSeekChatError
from app.services.llm_chat import LlmMessage, LlmToolSpec

logger = logging.getLogger(__name__)

DEFAULT_MAX_TOOL_ITERATIONS = 8

COACH_CHAT_SYSTEM_PROMPT = (
    "Ты помощник одного тренера sport-app. Отвечай по-русски, коротко, по фактам. "
    "Видишь только его клиентов. Время пиши как ЧЧ:ММ. day_of_week: 0 — понедельник. "
    "«Кто на этой неделе» — get_week_schedule. «Начисли 8» — add_sessions. "
    "«Убери 5 с баланса» — remove_sessions: баланс меньше, тренировка не засчитывается. "
    "«Тренировка прошла» или «заверши занятие» — сначала get_week_schedule, найди слот. "
    "Если слотов несколько, спроси какой. Если у слота нет вида, спроси вид. "
    "Потом спроси интенсивность кнопками: Средне, Интенсивно, Почти на максимум, Максимум. "
    "Это effort 5, 7, 9 и 10. Тренер может написать другое число от 1 до 10. "
    "complete_schedule_slot вызывай только когда известны слот, вид и интенсивность. "
    "complete_session — только если тренер просит списать одно занятие без слота расписания. "
    "Если неясно, снять с баланса или отметить тренировку прошедшей, спроси кнопками. "
    "«Перенеси» — сначала неделя, потом move_week_slot, не шаблон. "
    "«Собери тренировку» или «создай тренировку», если неясно вид это или лента, "
    "спроси кнопками: вид для календаря и калорий, лента для плеера, или оба. "
    "Вид — нагрузка с MET. Спроси состав и минуты, вызови draft_workout_type, покажи интервалы и MET. "
    "Перед новым видом вызови search_activities: если похожий вид уже есть, предложи взять его. "
    "После черновика вызови create_workout_type без confirm: превью и кнопки Да/Нет появятся сами. "
    "Не спрашивай «записывать?» обычным текстом. "
    "Лента — сценарий плеера. Сначала атлет, потом list_tape_targets. "
    "Предложи вид из его расписания. Если у вида уже есть лента, спроси заменить или выбрать другой. "
    "Если подходящего вида нет, предложи сначала создать вид и поставить его в расписание. "
    "Ленту без вида можно, только если тренер так сказал. "
    "Если нужны оба: сначала вид, после записи — расписание, потом лента. "
    "«Собери ленту и повесь на слот» — create_guided_workout с activity этого слота. "
    "Если слота ещё нет — set_week_slot. Если слот уже стоит, расписание не меняй. "
    "Привязать ленту можно только к виду, который уже стоит в расписании атлета на 8 недель. "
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
        self.last_tool_trace: list[dict[str, Any]] = []

    async def run(
        self,
        profile: CoachProfile,
        history: list[LlmMessage],
        pending_action: dict[str, Any] | None,
    ) -> CoachChatTurn:
        _ = profile
        self.last_tool_trace = []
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
                        self._remember_tool("offer_choices", {"ok": True})
                        return CoachChatTurn(question, None, choices)
                    args = dict(call.arguments)
                    args.pop("confirm", None)
                    payload = await self.tools.call(call.name, args)
                    self._remember_tool(call.name, payload)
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
        self._remember_tool(name, result)
        if not result.get("ok"):
            error = result.get("error") or "Запись не выполнена"
            return CoachChatTurn(str(error), None)
        answer, choices = await self._success_turn(pending, result)
        return CoachChatTurn(answer, None, choices)

    async def _success_turn(
        self,
        pending: dict[str, Any],
        result: dict[str, Any],
    ) -> tuple[str, list[dict[str, str]]]:
        tool = str(pending.get("tool") or "")
        if tool == "create_workout_type":
            workout = result.get("workout") if isinstance(result.get("workout"), dict) else {}
            name = str(workout.get("name") or pending.get("arguments", {}).get("name") or "тренировка")
            met = workout.get("average_met")
            duration = workout.get("total_duration_min")
            answer = (
                f"Сделано: вид «{name}», MET {met}, {duration} мин. "
                "Поставить его в расписание или сразу собрать ленту?"
            )
            return answer, [
                {"id": "1", "label": "Поставить в расписание", "value": "Поставить в расписание"},
                {"id": "2", "label": "Собрать ленту", "value": "Собрать ленту"},
                {"id": "3", "label": "Пока всё", "value": "Пока всё"},
            ]
        return await self._success_answer(pending, result), []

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
        if tool == "complete_schedule_slot":
            completion = result.get("completion") if isinstance(result.get("completion"), dict) else {}
            effort = completion.get("effort", arguments.get("effort"))
            try:
                label = effort_label(int(effort))
            except (TypeError, ValueError):
                label = "средне"
            return (
                f"Сделано: отметил тренировку {name} прошедшей, интенсивность {label}. "
                f"На балансе {balance}."
            )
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

    def _remember_tool(self, name: str, payload: dict[str, Any]) -> None:
        item: dict[str, Any] = {
            "name": name,
            "ok": bool(payload.get("ok")) or bool(payload.get("needs_confirm")),
        }
        if payload.get("needs_confirm"):
            item["needs_confirm"] = True
        if payload.get("error"):
            item["error"] = str(payload.get("error"))
            item["ok"] = False
        self.last_tool_trace.append(item)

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


def choices_from_effort_question(text: str) -> list[dict[str, str]]:
    if "?" not in text:
        return []
    folded = text.casefold()
    if "интенсив" not in folded and "усили" not in folded:
        return []
    labels = ["Средне", "Интенсивно", "Почти на максимум", "Максимум"]
    return [
        {"id": str(index), "label": label, "value": label}
        for index, label in enumerate(labels, start=1)
    ]


def choices_from_workout_goal(text: str) -> list[dict[str, str]]:
    folded = text.casefold()
    if "?" not in text and " или " not in folded:
        return []
    if "вид" not in folded or "лент" not in folded:
        return []
    labels = ["Вид для календаря", "Лента для плеера", "Вид и лента"]
    return [
        {"id": str(index), "label": label, "value": label}
        for index, label in enumerate(labels, start=1)
    ]


def choices_for_answer(text: str, athlete_names: list[str]) -> list[dict[str, str]]:
    return (
        choices_from_answer(text)
        or choices_from_athlete_question(text, athlete_names)
        or choices_from_workout_goal(text)
        or choices_from_effort_question(text)
    )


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
