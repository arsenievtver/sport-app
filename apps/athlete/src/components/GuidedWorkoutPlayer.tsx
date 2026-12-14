import { useCallback, useEffect, useRef, useState } from "react";
import {
  describeGuidedBlock,
  formatGuidedClock,
  formatGuidedLoadKg,
  guidedCurrentCue,
  guidedRemainingSec,
  guidedStepLabel,
  guidedUpcomingCue,
  reduceGuidedPlayer,
  startGuidedPlayer,
  type GuidedBlock,
  type GuidedSet,
  type GuidedWorkout,
  type PlayerEffect,
  type PlayerEvent,
  type PlayerState,
} from "@sport-app/shared";
import "./guided-player.css";

interface GuidedWorkoutPlayerProps {
  workout: GuidedWorkout;
  onClose: () => void;
}

let sharedAudio: AudioContext | null = null;

function audioCtor(): typeof AudioContext | null {
  if (typeof window === "undefined") return null;
  const legacy = window as Window & { webkitAudioContext?: typeof AudioContext };
  return window.AudioContext ?? legacy.webkitAudioContext ?? null;
}

function primeGuidedAudio(): void {
  const Ctor = audioCtor();
  if (!Ctor) return;
  if (!sharedAudio) sharedAudio = new Ctor();
  void sharedAudio.resume();
  window.speechSynthesis?.getVoices();
}

function playBell(): void {
  primeGuidedAudio();
  const ctx = sharedAudio;
  if (!ctx) return;
  const startAt = ctx.currentTime;
  [880, 660].forEach((freq, index) => {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    const start = startAt + index * 0.18;
    osc.type = "sine";
    osc.frequency.value = freq;
    gain.gain.setValueAtTime(0.0001, start);
    gain.gain.exponentialRampToValueAtTime(0.18, start + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.28);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(start);
    osc.stop(start + 0.3);
  });
}

function speak(text: string): void {
  if (!text || typeof window === "undefined" || !window.speechSynthesis) return;
  const utter = new SpeechSynthesisUtterance(text);
  utter.lang = "ru-RU";
  utter.rate = 1.02;
  window.speechSynthesis.cancel();
  window.setTimeout(() => window.speechSynthesis.speak(utter), 60);
}

function playEffect(effect: PlayerEffect): void {
  if (effect.bell) playBell();
  if (effect.say) speak(effect.say);
}

function currentSet(block: GuidedBlock, stepIndex: number): GuidedSet | null {
  if (block.kind !== "sets") return null;
  return block.sets[stepIndex] ?? null;
}

export function GuidedWorkoutPlayer({ workout, onClose }: GuidedWorkoutPlayerProps) {
  const [started, setStarted] = useState(false);
  const [player, setPlayer] = useState<PlayerState | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const stateRef = useRef<PlayerState | null>(null);

  useEffect(() => {
    return () => {
      window.speechSynthesis?.cancel();
    };
  }, []);

  useEffect(() => {
    if (!started) return;
    let released = false;
    let sentinel: WakeLockSentinel | null = null;
    void navigator.wakeLock
      ?.request("screen")
      .then((lock) => {
        if (released) void lock.release();
        else sentinel = lock;
      })
      .catch(() => undefined);
    return () => {
      released = true;
      void sentinel?.release();
    };
  }, [started]);

  const apply = useCallback(
    (event: PlayerEvent) => {
      const current = stateRef.current;
      if (!current) return;
      const result = reduceGuidedPlayer(workout, current, event, Date.now());
      if (result.state === current) return;
      stateRef.current = result.state;
      setPlayer(result.state);
      playEffect(result.effect);
    },
    [workout],
  );

  useEffect(() => {
    if (!started) return;
    const id = window.setInterval(() => {
      const tick = Date.now();
      setNow(tick);
      const current = stateRef.current;
      if (!current || current.phase === "done" || current.phase === "paused") return;
      const block = workout.blocks[current.blockIndex];
      if (
        current.phase === "work" &&
        block?.kind === "interval" &&
        !current.midpointFired &&
        current.endsAt != null
      ) {
        const totalMs = block.work_sec * 1000;
        const left = current.endsAt - tick;
        const elapsed = totalMs - left;
        if (block.rounds[current.stepIndex]?.midpoint_cue && elapsed >= totalMs / 2 && left > 500) {
          apply({ type: "midpoint" });
          return;
        }
      }
      if (current.endsAt != null && tick >= current.endsAt) apply({ type: "expire" });
    }, 200);
    return () => window.clearInterval(id);
  }, [apply, started, workout]);

  function begin() {
    primeGuidedAudio();
    const result = startGuidedPlayer(workout, Date.now());
    stateRef.current = result.state;
    setPlayer(result.state);
    setStarted(true);
    setNow(Date.now());
    playEffect(result.effect);
  }

  if (!started || !player) {
    return (
      <div className="guided-plan">
        <p className="guided-plan__lead text-secondary">
          Колокол и короткая фраза звучат поверх музыки. Экран лучше не гасить: таймер идёт, пока
          тренировка открыта.
        </p>
        <ol className="guided-plan__list">
          {workout.blocks.map((block, index) => (
            <li key={`${block.kind}-${index}`} className="guided-plan__item glass glass--panel">
              <span className="guided-plan__item-title">{block.title}</span>
              <span className="guided-plan__item-meta text-muted">{describeGuidedBlock(block)}</span>
            </li>
          ))}
        </ol>
        {workout.source_text ? (
          <details className="guided-plan__source">
            <summary>Текст тренера</summary>
            <p className="text-secondary">{workout.source_text}</p>
          </details>
        ) : null}
        <button type="button" className="btn btn-solid btn-solid--primary btn--block" onClick={begin}>
          Начать
        </button>
      </div>
    );
  }

  if (player.phase === "done") {
    return (
      <div className="guided-plan">
        <h2 className="guided-player__title">Готово</h2>
        <p className="guided-plan__lead text-secondary">
          Тренировка закрыта. В зачёт недели этот прогон не записывается.
        </p>
        <button type="button" className="btn btn-solid btn-solid--primary btn--block" onClick={onClose}>
          К списку
        </button>
      </div>
    );
  }

  const block = workout.blocks[player.blockIndex];
  if (!block) return null;

  const remaining = guidedRemainingSec(player, now);
  const upcoming = guidedUpcomingCue(workout, player);
  const set = currentSet(block, player.stepIndex);
  const showSet =
    block.kind === "sets" &&
    remaining == null &&
    (player.phase === "work" || player.resumePhase === "work");
  const cue = guidedCurrentCue(block, player.stepIndex);
  const phaseLabel =
    player.phase === "paused"
      ? "Пауза"
      : player.phase === "rest"
        ? "Отдых"
        : guidedStepLabel(block, player.stepIndex);

  const primary =
    player.phase === "paused"
      ? { label: "Продолжить", run: () => apply({ type: "resume" }) }
      : player.phase === "rest"
        ? { label: "Пропустить отдых", run: () => apply({ type: "complete" }) }
        : block.kind === "interval"
          ? null
          : {
              label: block.kind === "sets" ? "Подход готов" : "Готово",
              run: () => apply({ type: "complete" }),
            };

  const skipRound =
    player.phase === "work" && block.kind === "interval"
      ? { label: "Дальше", run: () => apply({ type: "complete" }) }
      : null;

  return (
    <div className="guided-player">
      <p className="guided-player__kicker text-muted">
        {phaseLabel}
        {workout.blocks.length > 1 ? ` · блок ${player.blockIndex + 1} из ${workout.blocks.length}` : ""}
      </p>
      <h2 className="guided-player__title">{block.title}</h2>
      {showSet && set ? (
        <>
          <p className="guided-player__hero">{set.reps}</p>
          <p className="guided-player__cue">
            {set.load_kg != null ? `${formatGuidedLoadKg(set.load_kg)} кг` : "свой вес"}
          </p>
        </>
      ) : remaining != null ? (
        <p className="guided-player__hero">{formatGuidedClock(remaining)}</p>
      ) : (
        <p className="guided-player__cue">{cue}</p>
      )}
      {!showSet && remaining != null && player.phase !== "rest" && cue !== block.title ? (
        <p className="guided-player__cue" aria-live="polite">
          {cue}
        </p>
      ) : null}
      {player.phase === "rest" && upcoming ? (
        <p className="guided-player__next text-secondary">Дальше: {upcoming}</p>
      ) : null}
      {(player.phase === "work" || player.phase === "paused") && block.detail ? (
        <p className="guided-player__detail text-secondary">{block.detail}</p>
      ) : null}
      <div className="guided-player__actions">
        {primary ? (
          <button type="button" className="btn btn-solid btn-solid--primary btn--block" onClick={primary.run}>
            {primary.label}
          </button>
        ) : null}
        {player.phase === "work" || player.phase === "rest" ? (
          <button
            type="button"
            className="btn btn-outline btn-outline--primary btn--block"
            onClick={() => apply({ type: "pause" })}
          >
            Пауза
          </button>
        ) : null}
        {skipRound ? (
          <button type="button" className="btn btn-outline btn-outline--primary btn--block" onClick={skipRound.run}>
            {skipRound.label}
          </button>
        ) : null}
        <button type="button" className="btn btn-outline btn-outline--muted btn--block" onClick={onClose}>
          Закончить
        </button>
      </div>
    </div>
  );
}
