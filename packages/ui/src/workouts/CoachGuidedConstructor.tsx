import { useEffect, useState } from "react";
import type { GuidedBlock, GuidedRound, GuidedSet } from "@sport-app/shared";
import {
  changeGuidedBlockKind,
  emptyGuidedBlock,
  minutesInputToSeconds,
  secondsToMinutesInput,
  type GuidedBlockKind,
} from "./guidedConstructor";

const KIND_OPTIONS: { value: GuidedBlockKind; label: string }[] = [
  { value: "interval", label: "По таймеру" },
  { value: "sets", label: "Подходы" },
  { value: "open", label: "Пока не скажет «готово»" },
];

function MinutesField({
  label,
  seconds,
  minSec,
  maxSec,
  disabled,
  onSeconds,
}: {
  label: string;
  seconds: number;
  minSec: number;
  maxSec: number;
  disabled?: boolean;
  onSeconds: (seconds: number) => void;
}) {
  const [text, setText] = useState(secondsToMinutesInput(seconds));
  useEffect(() => {
    setText(secondsToMinutesInput(seconds));
  }, [seconds]);

  return (
    <label className="coach-workouts__field">
      <span className="coach-workouts__field-label">{label}</span>
      <input
        className="glass-input"
        inputMode="decimal"
        value={text}
        disabled={disabled}
        onChange={(event) => setText(event.target.value)}
        onBlur={() => {
          const next = minutesInputToSeconds(text, minSec, maxSec);
          if (next == null) {
            setText(secondsToMinutesInput(seconds));
            return;
          }
          onSeconds(next);
          setText(secondsToMinutesInput(next));
        }}
      />
    </label>
  );
}

function moveItem<T>(items: T[], index: number, delta: number): T[] {
  const next = index + delta;
  if (next < 0 || next >= items.length) return items;
  const copy = items.slice();
  const [item] = copy.splice(index, 1);
  copy.splice(next, 0, item);
  return copy;
}

export function CoachGuidedConstructor({
  blocks,
  disabled,
  onChange,
}: {
  blocks: GuidedBlock[];
  disabled?: boolean;
  onChange: (blocks: GuidedBlock[]) => void;
}) {
  const update = (index: number, block: GuidedBlock) => {
    onChange(blocks.map((item, itemIndex) => (itemIndex === index ? block : item)));
  };

  return (
    <div className="coach-guided-builder">
      {blocks.map((block, index) => (
        <section key={index} className="glass glass--panel coach-guided-builder__block">
          <div className="coach-workouts__interval-head">
            <span className="coach-workouts__interval-index">Блок {index + 1}</span>
            <div className="coach-workouts__interval-actions">
              <button
                type="button"
                className="coach-btn coach-btn--muted"
                disabled={disabled || index === 0}
                onClick={() => onChange(moveItem(blocks, index, -1))}
              >
                Выше
              </button>
              <button
                type="button"
                className="coach-btn coach-btn--muted"
                disabled={disabled || index === blocks.length - 1}
                onClick={() => onChange(moveItem(blocks, index, 1))}
              >
                Ниже
              </button>
              <button
                type="button"
                className="coach-btn coach-btn--muted"
                disabled={disabled || blocks.length === 1}
                onClick={() => onChange(blocks.filter((_, itemIndex) => itemIndex !== index))}
              >
                Удалить
              </button>
            </div>
          </div>

          <label className="coach-workouts__field">
            <span className="coach-workouts__field-label">Как идёт</span>
            <select
              className="glass-input"
              value={block.kind}
              disabled={disabled}
              onChange={(event) =>
                update(index, changeGuidedBlockKind(block, event.target.value as GuidedBlockKind))
              }
            >
              {KIND_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>

          <label className="coach-workouts__field">
            <span className="coach-workouts__field-label">Название</span>
            <input
              className="glass-input"
              value={block.title}
              maxLength={200}
              disabled={disabled}
              onChange={(event) => update(index, { ...block, title: event.target.value })}
            />
          </label>

          <label className="coach-workouts__field">
            <span className="coach-workouts__field-label">Фраза в наушники</span>
            <input
              className="glass-input"
              value={block.cue}
              maxLength={200}
              disabled={disabled}
              onChange={(event) => update(index, { ...block, cue: event.target.value })}
            />
          </label>

          {block.kind === "interval" ? (
            <MinutesField
              label="Работа, мин"
              seconds={block.work_sec}
              minSec={5}
              maxSec={3600}
              disabled={disabled}
              onSeconds={(work_sec) => update(index, { ...block, work_sec })}
            />
          ) : null}

          <MinutesField
            label="Отдых после, мин"
            seconds={block.rest_sec}
            minSec={0}
            maxSec={900}
            disabled={disabled}
            onSeconds={(rest_sec) => update(index, { ...block, rest_sec })}
          />

          {block.kind === "interval" ? (
            <RoundEditor
              rounds={block.rounds}
              disabled={disabled}
              onChange={(rounds) => update(index, { ...block, rounds })}
            />
          ) : null}

          {block.kind === "sets" ? (
            <SetEditor
              sets={block.sets}
              disabled={disabled}
              onChange={(sets) => update(index, { ...block, sets })}
            />
          ) : null}
        </section>
      ))}

      <button
        type="button"
        className="coach-btn coach-btn--muted"
        disabled={disabled || blocks.length >= 40}
        onClick={() => onChange([...blocks, emptyGuidedBlock("interval")])}
      >
        Добавить блок
      </button>
    </div>
  );
}

function RoundEditor({
  rounds,
  disabled,
  onChange,
}: {
  rounds: GuidedRound[];
  disabled?: boolean;
  onChange: (rounds: GuidedRound[]) => void;
}) {
  return (
    <div className="coach-guided-builder__parts">
      <span className="coach-workouts__field-label">Раунды</span>
      {rounds.map((round, index) => (
        <div key={index} className="coach-guided-builder__part">
          <input
            className="glass-input"
            value={round.cue}
            maxLength={200}
            disabled={disabled}
            placeholder={`Раунд ${index + 1}`}
            onChange={(event) =>
              onChange(
                rounds.map((item, itemIndex) =>
                  itemIndex === index ? { ...item, cue: event.target.value } : item,
                ),
              )
            }
          />
          <input
            className="glass-input"
            value={round.midpoint_cue ?? ""}
            maxLength={200}
            disabled={disabled}
            placeholder="Фраза на середине, если нужна"
            onChange={(event) =>
              onChange(
                rounds.map((item, itemIndex) =>
                  itemIndex === index
                    ? { ...item, midpoint_cue: event.target.value || null }
                    : item,
                ),
              )
            }
          />
          <button
            type="button"
            className="coach-btn coach-btn--muted"
            disabled={disabled || rounds.length === 1}
            onClick={() => onChange(rounds.filter((_, itemIndex) => itemIndex !== index))}
          >
            Убрать раунд
          </button>
        </div>
      ))}
      <button
        type="button"
        className="coach-btn coach-btn--muted"
        disabled={disabled || rounds.length >= 30}
        onClick={() => onChange([...rounds, { cue: rounds[rounds.length - 1]?.cue || "Раунд" }])}
      >
        Добавить раунд
      </button>
    </div>
  );
}

function SetEditor({
  sets,
  disabled,
  onChange,
}: {
  sets: GuidedSet[];
  disabled?: boolean;
  onChange: (sets: GuidedSet[]) => void;
}) {
  return (
    <div className="coach-guided-builder__parts">
      <span className="coach-workouts__field-label">Подходы</span>
      {sets.map((set, index) => (
        <div key={index} className="coach-guided-builder__set">
          <label className="coach-workouts__field">
            <span className="coach-workouts__field-label">Повторы</span>
            <input
              className="glass-input"
              inputMode="numeric"
              value={String(set.reps)}
              disabled={disabled}
              onChange={(event) => {
                const reps = Number(event.target.value);
                if (!Number.isInteger(reps) || reps < 1) return;
                onChange(
                  sets.map((item, itemIndex) => (itemIndex === index ? { ...item, reps } : item)),
                );
              }}
            />
          </label>
          <label className="coach-workouts__field">
            <span className="coach-workouts__field-label">Кг</span>
            <input
              className="glass-input"
              inputMode="decimal"
              value={set.load_kg == null ? "" : String(set.load_kg)}
              disabled={disabled}
              placeholder="без веса"
              onChange={(event) => {
                const raw = event.target.value.trim().replace(",", ".");
                const load = raw === "" ? null : Number(raw);
                if (load != null && (!Number.isFinite(load) || load < 0)) return;
                onChange(
                  sets.map((item, itemIndex) =>
                    itemIndex === index ? { ...item, load_kg: load } : item,
                  ),
                );
              }}
            />
          </label>
          <button
            type="button"
            className="coach-btn coach-btn--muted"
            disabled={disabled || sets.length === 1}
            onClick={() => onChange(sets.filter((_, itemIndex) => itemIndex !== index))}
          >
            Убрать
          </button>
        </div>
      ))}
      <button
        type="button"
        className="coach-btn coach-btn--muted"
        disabled={disabled || sets.length >= 20}
        onClick={() => onChange([...sets, { reps: sets[sets.length - 1]?.reps || 10 }])}
      >
        Добавить подход
      </button>
    </div>
  );
}
