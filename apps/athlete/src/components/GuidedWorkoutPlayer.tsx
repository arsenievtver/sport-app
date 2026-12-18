import { useCallback, useEffect, useRef, useState } from "react";
import { completeAthleteScheduleSlot } from "@sport-app/api-client";
import {
  ACTIVITY_EFFORT_DEFAULT,
  ACTIVITY_EFFORT_MAX,
  ACTIVITY_EFFORT_MIN,
  clampActivityEffort,
  describeGuidedBlock,
  formatGuidedClock,
  formatGuidedLoadKg,
  formatPlannedSessionLoad,
  getActivityEffortLabel,
  GUIDED_PLAN_CREDIT_FRACTION,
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

export interface GuidedPlanSummary {
  activityName: string;
  durationMin: number;
  metValue: number | null;
  caloriesKcal: number | null;
  activityTypeId: string | null;
  occurrenceDate: string | null;
  startTime: string | null;
}

interface GuidedWorkoutPlayerProps {
  workout: GuidedWorkout;
  plan?: GuidedPlanSummary | null;
  onClose: () => void;
  onPlanLogged?: (sessionsBalance: number) => void;
}

type WrapUp =
  | { kind: "plain" }
  | { kind: "short" }
  | { kind: "log" }
  | { kind: "saved"; activityName: string };

let sharedAudio: AudioContext | null = null;
let mixReleaseTimer = 0;

/** Safari-only: how our cues share the phone with Yandex Music / Spotify. */
type GuidedAudioSessionType =
  | "auto"
  | "playback"
  | "transient"
  | "transient-solo"
  | "ambient"
  | "play-and-record";

function guidedAudioSession(): { type: GuidedAudioSessionType } | null {
  if (typeof navigator === "undefined") return null;
  const nav = navigator as Navigator & { audioSession?: { type: GuidedAudioSessionType } };
  return nav.audioSession ?? null;
}

/** Short cue on top of music (duck). Does not start Yandex again — only asks iOS to mix. */
function claimGuidedMix(): void {
  const session = guidedAudioSession();
  if (!session) return;
  try {
    session.type = "transient";
  } catch {
    /* ignore unsupported */
  }
}

/** Let other apps take the session back after a cue. */
function releaseGuidedMix(afterMs = 0): void {
  window.clearTimeout(mixReleaseTimer);
  const run = () => {
    const session = guidedAudioSession();
    if (!session) return;
    try {
      session.type = "auto";
    } catch {
      /* ignore */
    }
  };
  if (afterMs <= 0) {
    run();
    return;
  }
  mixReleaseTimer = window.setTimeout(run, afterMs);
}

function audioCtor(): typeof AudioContext | null {
  if (typeof window === "undefined") return null;
  const legacy = window as Window & { webkitAudioContext?: typeof AudioContext };
  return window.AudioContext ?? legacy.webkitAudioContext ?? null;
}

const RACE_START_SRC = "/sounds/race-start-beeps.mp3";
/** File: three beeps at 0/1/2s, long start from 3.0s — same as GUIDED_PREP_MS. */
const RACE_START_DURATION_MS = 4050;

let raceStartEl: HTMLAudioElement | null = null;

function raceStartAudio(): HTMLAudioElement | null {
  if (typeof window === "undefined") return null;
  if (!raceStartEl) {
    const el = new Audio(RACE_START_SRC);
    el.preload = "auto";
    el.setAttribute("playsinline", "true");
    raceStartEl = el;
  }
  return raceStartEl;
}

function stopRaceStart(): void {
  const el = raceStartEl;
  if (!el) return;
  el.pause();
  try {
    el.currentTime = 0;
  } catch {
    /* ignore */
  }
}

/**
 * Unlock audio only inside the Начать tap. Do not touch the session on app open —
 * that is what kills Yandex Music while the workout is still on the plan screen.
 */
function primeGuidedAudio(): void {
  const Ctor = audioCtor();
  if (Ctor) {
    if (!sharedAudio) sharedAudio = new Ctor();
    void sharedAudio.resume();
  }
  window.speechSynthesis?.getVoices();
  const race = raceStartAudio();
  if (!race) return;
  const volume = race.volume || 1;
  race.volume = 0.001;
  void race
    .play()
    .then(() => {
      race.pause();
      race.currentTime = 0;
      race.volume = volume;
    })
    .catch(() => {
      race.volume = volume;
    });
}

let speakTimer = 0;

/** Sports-timer beep or a two-note start horn. Square wave, not a soft sine. */
function blast(
  freq: number,
  at: number,
  duration: number,
  peak: number,
  voice: "beep" | "horn",
): void {
  const Ctor = audioCtor();
  if (Ctor && !sharedAudio) sharedAudio = new Ctor();
  void sharedAudio?.resume();
  const ctx = sharedAudio;
  if (!ctx) return;
  const start = ctx.currentTime + at;
  const filter = ctx.createBiquadFilter();
  filter.type = "bandpass";
  filter.frequency.value = voice === "beep" ? freq : freq * 1.35;
  filter.Q.value = voice === "beep" ? 6 : 0.85;
  const master = ctx.createGain();
  master.gain.setValueAtTime(0.0001, start);
  master.gain.linearRampToValueAtTime(peak, start + 0.004);
  master.gain.exponentialRampToValueAtTime(0.0001, start + Math.max(duration, 0.02));
  filter.connect(master);
  master.connect(ctx.destination);
  const ratios = voice === "beep" ? [1] : [1, 1.5];
  for (const ratio of ratios) {
    const osc = ctx.createOscillator();
    osc.type = "square";
    osc.frequency.value = freq * ratio;
    const gain = ctx.createGain();
    gain.gain.value = ratio === 1 ? 0.72 : 0.38;
    osc.connect(gain);
    gain.connect(filter);
    osc.start(start);
    osc.stop(start + duration + 0.03);
  }
}

function playPrepSynth(): void {
  blast(1960, 0, 0.055, 0.72, "beep");
  blast(1960, 0.22, 0.055, 0.72, "beep");
  blast(1960, 0.44, 0.055, 0.78, "beep");
}

function playGoSynth(at = 0): void {
  blast(620, at, 0.5, 0.9, "horn");
}

/** True when the race-start sample is playing (covers prep + go). */
function playRaceStart(): boolean {
  window.speechSynthesis?.cancel();
  const el = raceStartAudio();
  if (!el) return false;
  try {
    el.pause();
    el.currentTime = 0;
    const play = el.play();
    if (play && typeof play.then === "function") {
      void play.catch(() => undefined);
    }
    return true;
  } catch {
    return false;
  }
}

function playEnd(): void {
  blast(300, 0, 0.46, 0.82, "horn");
}

function playWarn(): void {
  blast(1760, 0, 0.06, 0.74, "beep");
  blast(1760, 0.16, 0.06, 0.74, "beep");
}

function playFinish(): void {
  blast(466, 0, 0.18, 0.8, "horn");
  blast(700, 0.16, 0.42, 0.92, "horn");
}

function speak(text: string, delayMs: number): void {
  if (!text || typeof window === "undefined" || !window.speechSynthesis) return;
  window.clearTimeout(speakTimer);
  speakTimer = window.setTimeout(() => {
    claimGuidedMix();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = "ru-RU";
    utter.rate = 1.02;
    const done = () => releaseGuidedMix(120);
    utter.onend = done;
    utter.onerror = done;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utter);
  }, delayMs);
}

function playEffect(effect: PlayerEffect): void {
  claimGuidedMix();
  let usedRace = false;
  if (effect.bell === "prep") {
    usedRace = playRaceStart();
    if (!usedRace) playPrepSynth();
  }
  if (effect.bell === "go") {
    // Long beep is already in the race sample started on prep — do not double-horn.
  }
  if (effect.bell === "start") {
    usedRace = playRaceStart();
    if (!usedRace) {
      playPrepSynth();
      playGoSynth(0.84);
    }
  }
  if (effect.bell === "end") playEnd();
  if (effect.bell === "warn") playWarn();
  if (effect.bell === "finish") playFinish();
  if (!effect.say) {
    const hold =
      effect.bell === "prep" || effect.bell === "start"
        ? usedRace
          ? RACE_START_DURATION_MS
          : effect.bell === "start"
            ? 1400
            : 600
        : effect.bell === "finish"
          ? 700
          : 550;
    releaseGuidedMix(hold);
    return;
  }
  const delay =
    effect.bell === "end"
      ? 280
      : effect.bell === "warn"
        ? 360
        : effect.bell === "finish"
          ? 520
          : 40;
  speak(effect.say, delay);
}

function planLoadLine(plan: GuidedPlanSummary): string | null {
  return formatPlannedSessionLoad({
    duration_min: plan.durationMin,
    met_value: plan.metValue,
    calories_kcal: plan.caloriesKcal,
  });
}

function currentSet(block: GuidedBlock, stepIndex: number): GuidedSet | null {
  if (block.kind !== "sets") return null;
  return block.sets[stepIndex] ?? null;
}

export function GuidedWorkoutPlayer({
  workout,
  plan = null,
  onClose,
  onPlanLogged,
}: GuidedWorkoutPlayerProps) {
  const [started, setStarted] = useState(false);
  const [player, setPlayer] = useState<PlayerState | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [wrapUp, setWrapUp] = useState<WrapUp | null>(null);
  const [effort, setEffort] = useState(ACTIVITY_EFFORT_DEFAULT);
  const [logBusy, setLogBusy] = useState(false);
  const [logError, setLogError] = useState<string | null>(null);
  const [controlsLocked, setControlsLocked] = useState(false);
  const unlockHoldRef = useRef<number | null>(null);
  const stateRef = useRef<PlayerState | null>(null);
  const elapsedRef = useRef({ accumulated: 0, segmentStart: null as number | null, paused: false });

  function clearUnlockHold(): void {
    if (unlockHoldRef.current != null) {
      window.clearTimeout(unlockHoldRef.current);
      unlockHoldRef.current = null;
    }
  }

  function startUnlockHold(): void {
    clearUnlockHold();
    unlockHoldRef.current = window.setTimeout(() => {
      unlockHoldRef.current = null;
      setControlsLocked(false);
    }, 800);
  }

  function elapsedMsNow(): number {
    const stamp = elapsedRef.current;
    let total = stamp.accumulated;
    if (stamp.segmentStart != null && !stamp.paused) total += Date.now() - stamp.segmentStart;
    return total;
  }

  function openWrapUp(): void {
    if (wrapUp) return;
    window.speechSynthesis?.cancel();
    stopRaceStart();
    const canLog =
      plan != null &&
      Boolean(plan.activityTypeId) &&
      Boolean(plan.occurrenceDate) &&
      Boolean(plan.startTime);
    if (!canLog || !plan) {
      setWrapUp({ kind: "plain" });
      return;
    }
    const needMs = plan.durationMin * 60_000 * GUIDED_PLAN_CREDIT_FRACTION;
    if (elapsedMsNow() < needMs) {
      setWrapUp({ kind: "short" });
      return;
    }
    setWrapUp({ kind: "log" });
  }

  useEffect(() => {
    return () => {
      window.clearTimeout(speakTimer);
      window.clearTimeout(mixReleaseTimer);
      stopRaceStart();
      window.speechSynthesis?.cancel();
    };
  }, []);

  useEffect(() => {
    if (!started || wrapUp) return;
    let released = false;
    let sentinel: WakeLockSentinel | null = null;

    const requestLock = () => {
      if (released || document.visibilityState !== "visible") return;
      void navigator.wakeLock
        ?.request("screen")
        .then((lock) => {
          if (released) {
            void lock.release();
            return;
          }
          sentinel = lock;
          lock.addEventListener("release", () => {
            if (!released && document.visibilityState === "visible") requestLock();
          });
        })
        .catch(() => undefined);
    };

    requestLock();
    const onVisible = () => {
      if (document.visibilityState === "visible") requestLock();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      released = true;
      document.removeEventListener("visibilitychange", onVisible);
      void sentinel?.release();
    };
  }, [started, wrapUp]);

  const apply = useCallback(
    (event: PlayerEvent) => {
      const current = stateRef.current;
      if (!current) return;
      const result = reduceGuidedPlayer(workout, current, event, Date.now());
      if (result.state === current) return;
      if (event.type === "pause" && result.state.phase === "paused") {
        const stamp = elapsedRef.current;
        if (stamp.segmentStart != null && !stamp.paused) {
          stamp.accumulated += Date.now() - stamp.segmentStart;
          stamp.segmentStart = null;
          stamp.paused = true;
        }
      }
      if (event.type === "resume" && result.state.phase !== "paused") {
        elapsedRef.current.segmentStart = Date.now();
        elapsedRef.current.paused = false;
      }
      stateRef.current = result.state;
      setPlayer(result.state);
      playEffect(result.effect);
    },
    [workout],
  );

  useEffect(() => {
    if (!started || wrapUp) return;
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
      if (
        current.phase === "rest" &&
        !current.warningFired &&
        current.endsAt != null &&
        block &&
        block.rest_sec > 10
      ) {
        const left = current.endsAt - tick;
        if (left <= 10_000 && left > 400) {
          apply({ type: "warn" });
          return;
        }
      }
      if (
        current.phase === "rest" &&
        !current.previewFired &&
        current.endsAt != null &&
        block &&
        block.rest_sec > 5
      ) {
        const left = current.endsAt - tick;
        if (left <= 5_000 && left > 400) {
          apply({ type: "preview" });
          return;
        }
      }
      if (current.endsAt != null && tick >= current.endsAt) apply({ type: "expire" });
    }, 200);
    return () => window.clearInterval(id);
  }, [apply, started, workout, wrapUp]);

  useEffect(() => {
    if (player?.phase === "done" && !wrapUp) openWrapUp();
  }, [player?.phase, wrapUp]);

  function begin() {
    primeGuidedAudio();
    elapsedRef.current = { accumulated: 0, segmentStart: Date.now(), paused: false };
    setWrapUp(null);
    setLogError(null);
    setEffort(ACTIVITY_EFFORT_DEFAULT);
    setControlsLocked(false);
    clearUnlockHold();
    const result = startGuidedPlayer(workout, Date.now());
    stateRef.current = result.state;
    setPlayer(result.state);
    setStarted(true);
    setNow(Date.now());
    playEffect(result.effect);
  }

  async function savePlanSlot(): Promise<void> {
    if (!plan?.activityTypeId || !plan.occurrenceDate || !plan.startTime) return;
    setLogBusy(true);
    setLogError(null);
    try {
      const result = await completeAthleteScheduleSlot({
        occurrence_date: plan.occurrenceDate,
        start_time: plan.startTime,
        activity_type_id: plan.activityTypeId,
        effort: clampActivityEffort(effort),
      });
      onPlanLogged?.(result.sessions_balance);
      setWrapUp({ kind: "saved", activityName: result.activity_name });
    } catch (error) {
      setLogError(error instanceof Error ? error.message : "Не удалось записать тренировку");
    } finally {
      setLogBusy(false);
    }
  }

  if (!started || !player) {
    return (
      <div className="guided-plan">
        {plan && planLoadLine(plan) ? (
          <p className="guided-player__plan text-secondary">{planLoadLine(plan)}</p>
        ) : null}
        <p className="guided-plan__lead text-secondary">
          Сначала голос говорит, что делать, потом стартовый сигнал как перед забегом. За десять
          секунд до конца отдыха — сигнал, за пять — что дальше. Во время подхода можно включить
          защиту от случайных нажатий. Экран стараемся не гасить сами — но телефон лучше не
          блокировать вручную.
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

  if (wrapUp || player.phase === "done") {
    const shortNotice =
      "Приложение не может учитывать эту тренировку, так как Вы потратили меньше запланированного времени.";
    return (
      <div className="guided-plan">
        <h2 className="guided-player__title">
          {wrapUp?.kind === "saved" ? "Записано" : wrapUp?.kind === "log" ? "Как прошло?" : "Готово"}
        </h2>
        {plan && planLoadLine(plan) && wrapUp?.kind !== "saved" ? (
          <p className="guided-player__plan text-secondary">{planLoadLine(plan)}</p>
        ) : null}
        {wrapUp?.kind === "short" ? (
          <p className="guided-plan__lead text-secondary">{shortNotice}</p>
        ) : null}
        {wrapUp?.kind === "plain" ? (
          <p className="guided-plan__lead text-secondary">
            Тренировка закрыта. В зачёт недели этот прогон не записывается.
          </p>
        ) : null}
        {wrapUp?.kind === "saved" ? (
          <p className="guided-plan__lead text-secondary">
            «{wrapUp.activityName}» учтена в плане и в неделе.
          </p>
        ) : null}
        {wrapUp?.kind === "log" ? (
          <>
            <p className="guided-plan__lead text-secondary">
              Отметь усилие — тренировка попадёт в журнал как занятие из плана.
            </p>
            <div className="athlete-add-workout__field">
              <div className="athlete-add-workout__effort-header">
                <span className="athlete-add-workout__label text-secondary">Усилие</span>
                <span className="athlete-add-workout__effort-value">{getActivityEffortLabel(effort)}</span>
              </div>
              <input
                type="range"
                className="athlete-add-workout__effort-input"
                min={ACTIVITY_EFFORT_MIN}
                max={ACTIVITY_EFFORT_MAX}
                step={1}
                value={effort}
                disabled={logBusy}
                aria-label="Усилие тренировки"
                onChange={(event) => setEffort(clampActivityEffort(Number(event.target.value)))}
              />
              <div className="athlete-add-workout__effort-scale">
                <span>Легко</span>
                <span>Максимум</span>
              </div>
            </div>
            {logError ? <p className="athlete-add-workout__error">{logError}</p> : null}
            <button
              type="button"
              className="btn btn-solid btn-solid--primary btn--block"
              disabled={logBusy}
              onClick={() => void savePlanSlot()}
            >
              {logBusy ? "Записываю…" : "Записать тренировку"}
            </button>
            <button type="button" className="btn btn-outline btn-outline--muted btn--block" onClick={onClose} disabled={logBusy}>
              Не записывать
            </button>
          </>
        ) : (
          <button type="button" className="btn btn-solid btn-solid--primary btn--block" onClick={onClose}>
            {plan ? "На главную" : "К списку"}
          </button>
        )}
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
  const announcing =
    player.phase === "announce" || (player.phase === "paused" && player.resumePhase === "announce");
  const preparing =
    player.phase === "ready" || (player.phase === "paused" && player.resumePhase === "ready");
  const phaseLabel =
    player.phase === "paused"
      ? "Пауза"
      : player.phase === "announce"
        ? "Дальше"
        : player.phase === "ready"
          ? "Приготовьтесь"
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
      {announcing || preparing ? (
        <p className="guided-player__cue guided-player__cue--lead">{cue}</p>
      ) : showSet && set ? (
        <>
          <p className="guided-player__cue guided-player__cue--lead">{cue}</p>
          <p className="guided-player__hero">{set.reps}</p>
          <p className="guided-player__cue">
            {set.load_kg != null ? `${formatGuidedLoadKg(set.load_kg)} кг` : "свой вес"}
          </p>
        </>
      ) : remaining != null ? (
        <p className="guided-player__hero">{formatGuidedClock(remaining)}</p>
      ) : (
        <p className="guided-player__cue guided-player__cue--lead">{cue}</p>
      )}
      {!announcing &&
      !preparing &&
      !showSet &&
      remaining != null &&
      player.phase !== "rest" &&
      cue !== block.title ? (
        <p className="guided-player__cue" aria-live="polite">
          {cue}
        </p>
      ) : null}
      {player.phase === "rest" && upcoming ? (
        <p className="guided-player__next text-secondary">После отдыха: {upcoming}</p>
      ) : null}
      {(player.phase === "work" || player.phase === "paused" || player.phase === "announce") &&
      block.detail ? (
        <p className="guided-player__detail text-secondary">{block.detail}</p>
      ) : null}
      <div className="guided-player__actions">
        {controlsLocked ? (
          <button
            type="button"
            className="btn btn-outline btn-outline--muted btn--block guided-player__unlock"
            onPointerDown={startUnlockHold}
            onPointerUp={clearUnlockHold}
            onPointerLeave={clearUnlockHold}
            onPointerCancel={clearUnlockHold}
          >
            Экран защищён · удерживайте, чтобы снять
          </button>
        ) : (
          <>
            {primary ? (
              <button type="button" className="btn btn-solid btn-solid--primary btn--block" onClick={primary.run}>
                {primary.label}
              </button>
            ) : null}
            {player.phase === "work" ||
            player.phase === "rest" ||
            player.phase === "ready" ||
            player.phase === "announce" ? (
              <button
                type="button"
                className="btn btn-outline btn-outline--primary btn--block"
                onClick={() => apply({ type: "pause" })}
              >
                Пауза
              </button>
            ) : null}
            {skipRound ? (
              <button
                type="button"
                className="btn btn-outline btn-outline--primary btn--block"
                onClick={skipRound.run}
              >
                {skipRound.label}
              </button>
            ) : null}
            <button
              type="button"
              className="btn btn-outline btn-outline--primary btn--block"
              onClick={() => setControlsLocked(true)}
            >
              Защита от нажатий
            </button>
            <button type="button" className="btn btn-outline btn-outline--muted btn--block" onClick={openWrapUp}>
              Закончить
            </button>
          </>
        )}
      </div>
    </div>
  );
}
