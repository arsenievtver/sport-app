import { useCallback, useEffect, useMemo, useState } from "react";
import {
  assignCoachGuidedWorkout,
  deleteCoachGuidedWorkout,
  draftCoachGuidedWorkoutChat,
  fetchCoachAthletes,
  fetchCoachGuidedActivities,
  fetchCoachGuidedWorkouts,
} from "@sport-app/api-client";
import type {
  CoachAthleteSummary,
  CoachGuidedScheduleActivity,
  CoachGuidedWorkoutListItem,
  GuidedBlock,
  GuidedDraftChatMessage,
} from "@sport-app/shared";
import { SelectPicker } from "../select/SelectPicker";
import { CoachGuidedConstructor } from "./CoachGuidedConstructor";
import { cleanGuidedBlocks, validateGuidedConstructor } from "./guidedConstructor";

type Mode = "list" | "dialog" | "constructor";

export function CoachGuidedWorkoutsPanel({ onBack }: { onBack?: () => void } = {}) {
  const [mode, setMode] = useState<Mode>("list");
  const [workouts, setWorkouts] = useState<CoachGuidedWorkoutListItem[]>([]);
  const [athletes, setAthletes] = useState<CoachAthleteSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [composer, setComposer] = useState("");
  const [messages, setMessages] = useState<GuidedDraftChatMessage[]>([]);
  const [sourceText, setSourceText] = useState("");
  const [blocks, setBlocks] = useState<GuidedBlock[]>([]);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [repaired, setRepaired] = useState(false);
  const [talking, setTalking] = useState(false);
  const [athleteId, setAthleteId] = useState("");
  const [activities, setActivities] = useState<CoachGuidedScheduleActivity[]>([]);
  const [activityId, setActivityId] = useState("");
  const [activitiesLoading, setActivitiesLoading] = useState(false);
  const [assigning, setAssigning] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const activeAthletes = useMemo(
    () => athletes.filter((item) => item.link_status === "active"),
    [athletes],
  );
  const selectedActivity = activities.find((item) => item.activity_type_id === activityId) ?? null;

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [nextWorkouts, nextAthletes] = await Promise.all([
        fetchCoachGuidedWorkouts(),
        fetchCoachAthletes(),
      ]);
      setWorkouts(nextWorkouts);
      setAthletes(nextAthletes);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось загрузить тренировки");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!athleteId) {
      setActivities([]);
      setActivityId("");
      return;
    }
    let cancelled = false;
    setActivitiesLoading(true);
    void fetchCoachGuidedActivities(athleteId)
      .then((items) => {
        if (cancelled) return;
        setActivities(items);
        setActivityId((current) =>
          items.some((item) => item.activity_type_id === current) ? current : "",
        );
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setActivities([]);
        setError(err instanceof Error ? err.message : "Не удалось загрузить расписание");
      })
      .finally(() => {
        if (!cancelled) setActivitiesLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [athleteId]);

  const resetDraft = () => {
    setTitle("");
    setComposer("");
    setMessages([]);
    setSourceText("");
    setBlocks([]);
    setWarnings([]);
    setRepaired(false);
    setAthleteId("");
    setActivityId("");
  };

  const openDialog = () => {
    resetDraft();
    setMode("dialog");
    setError(null);
  };

  const backToList = () => {
    setMode("list");
    setError(null);
    resetDraft();
  };

  const sendDialog = async () => {
    const text = composer.trim();
    if (!text) {
      setError("Напишите сообщение");
      return;
    }
    if (messages.length === 0 && text.length < 8) {
      setError("Опишите тренировку текстом");
      return;
    }
    const nextMessages: GuidedDraftChatMessage[] = [...messages, { role: "user", text }];
    setTalking(true);
    setError(null);
    setComposer("");
    setMessages(nextMessages);
    try {
      const reply = await draftCoachGuidedWorkoutChat(nextMessages, title);
      if (reply.status === "ask" && reply.message) {
        setMessages([...nextMessages, { role: "assistant", text: reply.message }]);
        return;
      }
      if (reply.status === "draft" && reply.draft) {
        setTitle(reply.draft.title);
        setSourceText(reply.draft.source_text);
        setBlocks(reply.draft.blocks);
        setWarnings(reply.draft.warnings);
        setRepaired(reply.draft.repaired);
        setMessages([
          ...nextMessages,
          { role: "assistant", text: "Собрал черновик. Проверьте блоки и поправьте, если нужно." },
        ]);
        setMode("constructor");
        return;
      }
      setError("Не получилось разобрать ответ. Напишите ещё раз.");
    } catch (err) {
      setMessages(messages);
      setComposer(text);
      setError(err instanceof Error ? err.message : "Не удалось разобрать тренировку");
    } finally {
      setTalking(false);
    }
  };

  const handleAssign = async () => {
    if (!athleteId) {
      setError("Выберите атлета");
      return;
    }
    const cleaned = cleanGuidedBlocks(blocks);
    const problem = validateGuidedConstructor(title, cleaned);
    if (problem) {
      setError(problem);
      return;
    }
    let replaceExisting = false;
    if (selectedActivity?.guided_workout_id) {
      const ok = window.confirm(
        `У «${selectedActivity.activity_name}» уже есть лента «${selectedActivity.guided_title ?? "без названия"}». Заменить её?`,
      );
      if (!ok) return;
      replaceExisting = true;
    }
    setAssigning(true);
    setError(null);
    try {
      await assignCoachGuidedWorkout({
        athlete_id: athleteId,
        title: title.trim(),
        source_text: sourceText || null,
        blocks: cleaned,
        activity_type_id: activityId || null,
        replace_existing: replaceExisting,
      });
      await load();
      backToList();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось назначить тренировку");
    } finally {
      setAssigning(false);
    }
  };

  const handleDelete = async (workout: CoachGuidedWorkoutListItem) => {
    if (!window.confirm(`Удалить ленту «${workout.title}» у ${workout.athlete_name}?`)) return;
    setDeletingId(workout.id);
    setError(null);
    try {
      await deleteCoachGuidedWorkout(workout.id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось удалить");
    } finally {
      setDeletingId(null);
    }
  };

  if (loading && mode === "list") {
    return <p className="text-muted">Загрузка…</p>;
  }

  if (mode === "dialog") {
    return (
      <div className="coach-workouts">
        <button type="button" className="coach-workouts__back text-secondary" onClick={backToList}>
          ← К списку
        </button>
        <p className="coach-workouts__hint text-muted">
          Вставьте план как есть. Если чего-то не хватит, я уточню. Потом блоки можно поправить
          руками.
        </p>
        <label className="coach-workouts__field">
          <span className="coach-workouts__field-label">Название, если хотите своё</span>
          <input
            className="glass-input"
            value={title}
            maxLength={200}
            placeholder="Например: Бокс"
            disabled={talking}
            onChange={(event) => setTitle(event.target.value)}
          />
        </label>
        {messages.length > 0 ? (
          <ol className="coach-guided-chat">
            {messages.map((item, index) => (
              <li
                key={`${item.role}-${index}`}
                className={
                  item.role === "user"
                    ? "coach-guided-chat__bubble coach-guided-chat__bubble--coach"
                    : "coach-guided-chat__bubble"
                }
              >
                <span className="text-muted">{item.role === "user" ? "Вы" : "Помощник"}</span>
                <span>{item.text}</span>
              </li>
            ))}
          </ol>
        ) : null}
        <label className="coach-workouts__field">
          <span className="coach-workouts__field-label">
            {messages.length === 0 ? "Текст тренировки" : "Ответ"}
          </span>
          <textarea
            className="glass-input coach-workouts__ai-text"
            value={composer}
            rows={messages.length === 0 ? 8 : 3}
            maxLength={4000}
            placeholder={
              messages.length === 0
                ? "Например:\nРазминка 10 мин\nМешок 7 раундов по 2 мин, отдых 1 мин\nЗаминка"
                : "Ответьте на вопрос"
            }
            disabled={talking}
            onChange={(event) => setComposer(event.target.value)}
          />
        </label>
        <button
          type="button"
          className="coach-btn coach-btn--primary"
          disabled={talking}
          onClick={() => void sendDialog()}
        >
          {talking ? "Думаю…" : messages.length === 0 ? "Отправить" : "Ответить"}
        </button>
        {blocks.length > 0 ? (
          <button
            type="button"
            className="coach-btn coach-btn--muted"
            disabled={talking}
            onClick={() => setMode("constructor")}
          >
            Вернуться к блокам
          </button>
        ) : null}
        {error ? <p className="auth-error">{error}</p> : null}
      </div>
    );
  }

  if (mode === "constructor") {
    return (
      <div className="coach-workouts">
        <button
          type="button"
          className="coach-workouts__back text-secondary"
          onClick={() => {
            setError(null);
            setMode("dialog");
          }}
        >
          ← К диалогу
        </button>
        {repaired ? (
          <p className="coach-workouts__hint text-muted">
            Первый разбор не прошёл проверку, модель поправила его. Посмотрите блоки.
          </p>
        ) : (
          <p className="coach-workouts__hint text-muted">
            Поправьте время, фразы и подходы, если что-то собралось не так.
          </p>
        )}
        <label className="coach-workouts__field">
          <span className="coach-workouts__field-label">Название</span>
          <input
            className="glass-input"
            value={title}
            maxLength={200}
            disabled={assigning}
            onChange={(event) => setTitle(event.target.value)}
          />
        </label>
        <CoachGuidedConstructor blocks={blocks} disabled={assigning} onChange={setBlocks} />
        {warnings.length > 0 ? (
          <ul className="coach-workouts__ai-warnings text-muted">
            {warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        ) : null}

        <label className="coach-workouts__field">
          <span className="coach-workouts__field-label">Атлет</span>
          <SelectPicker
            value={athleteId}
            emptyLabel="Выберите атлета"
            disabled={assigning}
            options={activeAthletes.map((item) => ({
              value: item.athlete_id,
              label: item.display_name,
            }))}
            onChange={setAthleteId}
          />
        </label>

        <label className="coach-workouts__field">
          <span className="coach-workouts__field-label">Тренировка в расписании</span>
          <SelectPicker
            value={activityId}
            emptyLabel={
              !athleteId
                ? "Сначала атлет"
                : activitiesLoading
                  ? "Загрузка…"
                  : activities.length === 0
                    ? "Нет вида в расписании"
                    : "Без привязки к расписанию"
            }
            disabled={assigning || !athleteId || activitiesLoading}
            options={[
              { value: "", label: "Без привязки к расписанию" },
              ...activities.map((item) => ({
                value: item.activity_type_id,
                label: item.guided_title
                  ? `${item.activity_name} · уже есть «${item.guided_title}»`
                  : item.activity_name,
              })),
            ]}
            onChange={setActivityId}
          />
          <span className="coach-workouts__field-tip">
            Если выбрать вид из расписания, атлет откроет ленту с главной. Калории посчитает этот
            вид.
          </span>
        </label>

        <div className="coach-workouts__footer">
          <button
            type="button"
            className="coach-btn coach-btn--primary"
            disabled={assigning}
            onClick={() => void handleAssign()}
          >
            {assigning ? "Назначаю…" : "Назначить атлету"}
          </button>
        </div>
        {error ? <p className="auth-error">{error}</p> : null}
      </div>
    );
  }

  return (
    <div className="coach-workouts">
      {onBack ? (
        <button type="button" className="coach-workouts__back text-secondary" onClick={onBack}>
          ← Настройки
        </button>
      ) : null}
      <div className="coach-workouts__list-head">
        <p className="coach-workouts__hint text-muted">
          Лента для плеера: атлет идёт по блокам. Это не «Мои тренировки» для калорий.
        </p>
        <button type="button" className="coach-btn coach-btn--primary" onClick={openDialog}>
          Новая
        </button>
      </div>
      {workouts.length === 0 ? (
        <p className="text-muted">Пока нет лент. Соберите первую из текста.</p>
      ) : (
        <ul className="coach-workouts__list">
          {workouts.map((workout) => (
            <li key={workout.id} className="glass glass--panel coach-guided__card">
              <strong>{workout.title}</strong>
              <span className="text-secondary">
                {workout.athlete_name}
                {workout.activity_name ? ` · ${workout.activity_name}` : " · без расписания"}
              </span>
              <button
                type="button"
                className="coach-btn coach-btn--muted"
                disabled={deletingId === workout.id}
                onClick={() => void handleDelete(workout)}
              >
                {deletingId === workout.id ? "Удаляю…" : "Удалить"}
              </button>
            </li>
          ))}
        </ul>
      )}
      {error ? <p className="auth-error">{error}</p> : null}
    </div>
  );
}
