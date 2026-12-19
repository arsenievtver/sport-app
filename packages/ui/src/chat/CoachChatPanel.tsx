import { useEffect, useRef, useState } from "react";
import {
  createCoachAiChatThread,
  fetchCoachAiChatMessages,
  humanizeFetchError,
  sendCoachAiChatMessage,
} from "@sport-app/api-client";
import {
  AI_CHAT_MAX_MESSAGE_LENGTH,
  type CoachAiChatChoice,
  type CoachAiChatMessage,
} from "@sport-app/shared";
import { IconArrowUp } from "../icons/UiIcons";

function bubbleClassName(role: string): string {
  if (role === "user") {
    return "coach-chat__bubble coach-chat__bubble--user";
  }
  return "coach-chat__bubble coach-chat__bubble--assistant";
}

const CONFIRM_CHOICES: CoachAiChatChoice[] = [
  { id: "yes", label: "Да", value: "да" },
  { id: "no", label: "Нет", value: "нет" },
];

function choicesForMessage(message: CoachAiChatMessage): CoachAiChatChoice[] {
  if (message.choices && message.choices.length > 0) return message.choices;
  const text = message.content.toLocaleLowerCase("ru");
  if (text.includes("напишите «да»") || text.includes("подтверждаете")) {
    return CONFIRM_CHOICES;
  }
  return [];
}

export function CoachChatPanel({ onBack }: { onBack?: () => void } = {}) {
  const [threadId, setThreadId] = useState<string | null>(null);
  const [messages, setMessages] = useState<CoachAiChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [booting, setBooting] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setBooting(true);
      setError(null);
      try {
        const thread = await createCoachAiChatThread({});
        if (cancelled) return;
        setThreadId(thread.id);
        setMessages([]);
        window.setTimeout(() => inputRef.current?.focus(), 50);
      } catch (err) {
        if (!cancelled) setError(humanizeFetchError(err));
      } finally {
        if (!cancelled) setBooting(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!listRef.current) return;
    listRef.current.scrollTop = listRef.current.scrollHeight;
  }, [messages, sending]);

  const send = async (text?: string) => {
    const content = (text ?? draft).trim();
    if (!content || !threadId || sending) return;
    if (content.length > AI_CHAT_MAX_MESSAGE_LENGTH) {
      setError(`Сообщение слишком длинное (макс. ${AI_CHAT_MAX_MESSAGE_LENGTH})`);
      return;
    }

    setSending(true);
    setError(null);
    setDraft("");
    const optimisticId = `local-${Date.now()}`;
    setMessages((prev) => [
      ...prev.map((item) => ({ ...item, choices: [] })),
      {
        id: optimisticId,
        role: "user",
        content,
        created_at: new Date().toISOString(),
      },
    ]);

    try {
      const result = await sendCoachAiChatMessage(threadId, { content });
      setMessages((prev) => [
        ...prev.filter((item) => item.id !== optimisticId),
        result.user_message,
        result.assistant_message,
      ]);
    } catch (err) {
      setDraft(content);
      setError(humanizeFetchError(err));
      try {
        const list = await fetchCoachAiChatMessages(threadId);
        setMessages(list);
      } catch {
        setMessages((prev) => prev.filter((item) => item.id !== optimisticId));
      }
    } finally {
      setSending(false);
      window.setTimeout(() => inputRef.current?.focus(), 50);
    }
  };

  const lastAssistant = [...messages].reverse().find((item) => item.role === "assistant");
  const activeChoices =
    !sending && lastAssistant && messages[messages.length - 1]?.id === lastAssistant.id
      ? choicesForMessage(lastAssistant)
      : [];

  return (
    <div className="coach-chat">
      {onBack ? (
        <button type="button" className="coach-workouts__back text-secondary" onClick={onBack}>
          ← Назад
        </button>
      ) : null}
      <p className="coach-chat__hint text-muted">
        Спроси про клиентов, расписание, ленты или как что сделать в кабинете. Запись выполнится после «да».
      </p>
      {error ? <p className="coach-chat__error">{error}</p> : null}
      <div className="coach-chat__messages" ref={listRef}>
        {booting ? <p className="text-muted">Готовлю чат…</p> : null}
        {!booting && messages.length === 0 ? (
          <p className="coach-chat__empty-hint text-muted">
            Например: кто на этой неделе? или у Маши кончились занятия, начисли 8.
          </p>
        ) : null}
        {messages.map((message) => (
          <div key={message.id} className={bubbleClassName(message.role)}>
            {message.content}
          </div>
        ))}
        {activeChoices.length > 0 ? (
          <div className="coach-chat__choices">
            {activeChoices.map((choice: CoachAiChatChoice) => (
              <button
                key={choice.id}
                type="button"
                className="coach-chat__choice"
                disabled={sending || !threadId}
                onClick={() => void send(choice.value)}
              >
                {choice.label}
              </button>
            ))}
            <p className="coach-chat__choice-hint text-muted">Или напишите свой ответ.</p>
          </div>
        ) : null}
        {sending ? (
          <div className="coach-chat__bubble coach-chat__bubble--assistant coach-chat__typing">Думаю…</div>
        ) : null}
      </div>
      <form
        className="coach-chat__composer"
        onSubmit={(event) => {
          event.preventDefault();
          void send();
        }}
      >
        <textarea
          ref={inputRef}
          className="coach-chat__input"
          rows={2}
          value={draft}
          maxLength={AI_CHAT_MAX_MESSAGE_LENGTH}
          placeholder="Напиши помощнику…"
          disabled={sending || booting || !threadId}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              void send();
            }
          }}
        />
        <button
          type="submit"
          className="coach-chat__send"
          aria-label="Отправить"
          disabled={sending || booting || !threadId || !draft.trim()}
        >
          <IconArrowUp />
        </button>
      </form>
    </div>
  );
}
