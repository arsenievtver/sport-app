/** Playable coach session: intervals run themselves, strength waits for the athlete. */

export type GuidedRound = {
  cue: string;
  midpoint_cue?: string | null;
};

export type GuidedSet = {
  reps: number;
  load_kg?: number | null;
  note?: string | null;
};

type GuidedBlockBase = {
  title: string;
  cue: string;
  detail?: string | null;
  rest_sec: number;
};

export type GuidedIntervalBlock = GuidedBlockBase & {
  kind: "interval";
  work_sec: number;
  rounds: GuidedRound[];
};

export type GuidedSetsBlock = GuidedBlockBase & {
  kind: "sets";
  sets: GuidedSet[];
};

export type GuidedOpenBlock = GuidedBlockBase & {
  kind: "open";
};

export type GuidedBlock = GuidedIntervalBlock | GuidedSetsBlock | GuidedOpenBlock;

export type GuidedWorkout = {
  id: string;
  title: string;
  source_text?: string | null;
  blocks: GuidedBlock[];
  created_at: string;
  activity_type_id?: string | null;
};

export type GuidedWorkoutDraft = {
  title: string;
  source_text: string;
  blocks: GuidedBlock[];
  warnings: string[];
  repaired: boolean;
};

export type GuidedDraftChatMessage = {
  role: "user" | "assistant";
  text: string;
};

export type GuidedDraftChatResponse = {
  status: "ask" | "draft";
  message?: string | null;
  draft?: GuidedWorkoutDraft | null;
};

export type CoachGuidedScheduleActivity = {
  activity_type_id: string;
  activity_name: string;
  guided_workout_id?: string | null;
  guided_title?: string | null;
};

export type CoachGuidedWorkoutListItem = {
  id: string;
  athlete_id: string;
  athlete_name: string;
  title: string;
  activity_type_id?: string | null;
  activity_name?: string | null;
  created_at: string;
};

export type CoachGuidedAssignPayload = {
  athlete_id: string;
  title: string;
  source_text?: string | null;
  blocks: GuidedBlock[];
  activity_type_id?: string | null;
  replace_existing?: boolean;
};

/** Ready phase until the long start beep. Matches race-start-beeps.mp3 (go at 3.0s). */
export const GUIDED_PREP_MS = 3000;

/** Speak the next exercise this many ms before rest ends (after the 10s warning). */
export const GUIDED_REST_PREVIEW_MS = 5_000;

export const GUIDED_REST_WARNING_MS = 10_000;

export type PlayerPhase = "announce" | "ready" | "work" | "rest" | "paused" | "done";

export type PlayerState = {
  blockIndex: number;
  stepIndex: number;
  phase: PlayerPhase;
  endsAt: number | null;
  pausedRemainingMs: number | null;
  midpointFired: boolean;
  /** Last 10 seconds of rest already signalled. */
  warningFired: boolean;
  /** Next exercise already spoken during rest — skip announce before the race start. */
  previewFired: boolean;
  resumePhase: "announce" | "ready" | "work" | "rest" | null;
};

/** prep — race sample. go — long beep moment (sample already playing). start — race for sets/open. */
export type GuidedBell = "prep" | "go" | "start" | "end" | "warn" | "finish";

export type PlayerEffect = {
  bell: GuidedBell | null;
  say: string | null;
};

export type PlayerEvent =
  | { type: "expire" }
  | { type: "complete" }
  | { type: "pause" }
  | { type: "resume" }
  | { type: "midpoint" }
  | { type: "warn" }
  | { type: "preview" };

export type PlayerResult = {
  state: PlayerState;
  effect: PlayerEffect;
};

const SILENT: PlayerEffect = { bell: null, say: null };

type Script = { blocks: GuidedBlock[] };

export function formatGuidedClock(totalSec: number): string {
  const sec = Math.max(0, Math.round(totalSec));
  const minutes = Math.floor(sec / 60);
  const seconds = sec % 60;
  return `${minutes}:${seconds.toString().padStart(2, "0")}`;
}

export function formatGuidedLoadKg(value: number): string {
  if (Number.isInteger(value)) return String(value);
  return String(Math.round(value * 10) / 10).replace(".", ",");
}

export function spokenSetCue(block: GuidedSetsBlock, set: GuidedSet | undefined): string {
  if (!set) return block.cue;
  const parts = [block.cue];
  if (set.load_kg != null) parts.push(`${formatGuidedLoadKg(set.load_kg)} кило`);
  parts.push(`${set.reps} раз`);
  if (set.note) parts.push(set.note);
  return parts.join(", ");
}

export function guidedStepCount(block: GuidedBlock): number {
  if (block.kind === "interval") return block.rounds.length;
  if (block.kind === "sets") return block.sets.length;
  return 1;
}

export function guidedCurrentCue(block: GuidedBlock, stepIndex: number): string {
  if (block.kind === "interval") return block.rounds[stepIndex]?.cue ?? block.cue;
  if (block.kind === "sets") return spokenSetCue(block, block.sets[stepIndex]);
  return block.cue;
}

/** What to speak before the race start — keep the coach wording, do not shorten. */
export function guidedSpeakLabel(block: GuidedBlock, stepIndex: number): string {
  if (block.kind === "interval") {
    if (block.rounds.length > 1) return block.rounds[stepIndex]?.cue ?? block.cue;
    return block.cue || block.title;
  }
  if (block.kind === "sets") return spokenSetCue(block, block.sets[stepIndex]);
  return block.cue || block.title;
}

export function guidedAnnounceHoldMs(text: string): number {
  // Rough ru-RU TTS pace; long coach lines need room before the race beeps.
  return Math.min(14_000, Math.max(2500, 900 + text.length * 55));
}

export function guidedStepLabel(block: GuidedBlock, stepIndex: number): string {
  if (block.kind === "interval") {
    if (block.rounds.length > 1) return `Раунд ${stepIndex + 1} из ${block.rounds.length}`;
    return "Раунд";
  }
  if (block.kind === "sets") return `Подход ${stepIndex + 1} из ${block.sets.length}`;
  return "До сигнала";
}

export function describeGuidedBlock(block: GuidedBlock): string {
  if (block.kind === "interval") {
    const work = formatGuidedClock(block.work_sec);
    const rest = block.rest_sec > 0 ? `, отдых ${formatGuidedClock(block.rest_sec)}` : "";
    if (block.rounds.length > 1) return `${block.rounds.length} × ${work}${rest}`;
    return `${work}${rest}`;
  }
  if (block.kind === "sets") {
    const loads = block.sets
      .map((set) =>
        set.load_kg != null ? `${set.reps} × ${formatGuidedLoadKg(set.load_kg)} кг` : String(set.reps),
      )
      .join(", ");
    const rest = block.rest_sec > 0 ? ` · отдых ${formatGuidedClock(block.rest_sec)}` : "";
    return `${loads}${rest}`;
  }
  return "пока не скажешь «готово»";
}

export function guidedWorkoutPreview(blocks: GuidedBlock[]): string {
  const titles = blocks.map((block) => block.title);
  if (titles.length <= 4) return titles.join(" · ");
  return `${titles.slice(0, 3).join(" · ")} · ещё ${titles.length - 3}`;
}

export function guidedUpcomingCue(workout: Script, state: PlayerState): string | null {
  if (state.phase !== "rest") return null;
  const block = workout.blocks[state.blockIndex];
  if (!block) return null;
  if (state.stepIndex + 1 < guidedStepCount(block)) {
    return guidedCurrentCue(block, state.stepIndex + 1);
  }
  const next = workout.blocks[state.blockIndex + 1];
  if (!next) return null;
  return guidedCurrentCue(next, 0);
}

export function guidedUpcomingSpeakLabel(workout: Script, state: PlayerState): string | null {
  if (state.phase !== "rest") return null;
  const block = workout.blocks[state.blockIndex];
  if (!block) return null;
  if (state.stepIndex + 1 < guidedStepCount(block)) {
    return guidedSpeakLabel(block, state.stepIndex + 1);
  }
  const next = workout.blocks[state.blockIndex + 1];
  if (!next) return null;
  return guidedSpeakLabel(next, 0);
}

export function guidedRestAnnouncement(workout: Script, restState: PlayerState): string {
  const next = guidedUpcomingSpeakLabel(workout, restState);
  if (!next) return "Отдых";
  return `Отдых. После отдыха: ${next}`;
}

export function guidedRemainingSec(state: PlayerState, now: number): number | null {
  if (state.phase === "paused") {
    if (state.pausedRemainingMs == null) return null;
    return Math.max(0, Math.ceil(state.pausedRemainingMs / 1000));
  }
  if (state.endsAt == null) return null;
  return Math.max(0, Math.ceil((state.endsAt - now) / 1000));
}

function doneState(): PlayerState {
  return {
    blockIndex: 0,
    stepIndex: 0,
    phase: "done",
    endsAt: null,
    pausedRemainingMs: null,
    midpointFired: false,
    warningFired: false,
    previewFired: false,
    resumePhase: null,
  };
}

function unchanged(state: PlayerState): PlayerResult {
  return { state, effect: SILENT };
}

function finish(): PlayerResult {
  return { state: doneState(), effect: { bell: "finish", say: "Конец" } };
}

function beginIntervalWork(workout: Script, state: PlayerState, now: number): PlayerResult {
  const block = workout.blocks[state.blockIndex];
  if (!block || block.kind !== "interval") return finish();
  return {
    state: {
      blockIndex: state.blockIndex,
      stepIndex: state.stepIndex,
      phase: "work",
      endsAt: now + block.work_sec * 1000,
      pausedRemainingMs: null,
      midpointFired: false,
      warningFired: false,
      previewFired: false,
      resumePhase: null,
    },
    // Cue was spoken in announce/preview; race sample already carries the long beep.
    effect: { bell: "go", say: null },
  };
}

/** Race start (intervals) or race + work (sets/open). Voice already happened. */
function beginArmed(
  workout: Script,
  blockIndex: number,
  stepIndex: number,
  now: number,
): PlayerResult {
  const block = workout.blocks[blockIndex];
  if (!block) return finish();
  if (block.kind === "interval") {
    return {
      state: {
        blockIndex,
        stepIndex,
        phase: "ready",
        endsAt: now + GUIDED_PREP_MS,
        pausedRemainingMs: null,
        midpointFired: false,
        warningFired: false,
        previewFired: false,
        resumePhase: null,
      },
      effect: { bell: "prep", say: null },
    };
  }
  return {
    state: {
      blockIndex,
      stepIndex,
      phase: "work",
      endsAt: null,
      pausedRemainingMs: null,
      midpointFired: false,
      warningFired: false,
      previewFired: false,
      resumePhase: null,
    },
    effect: { bell: "start", say: null },
  };
}

function enterStep(
  workout: Script,
  blockIndex: number,
  stepIndex: number,
  now: number,
  alreadyAnnounced = false,
): PlayerResult {
  const block = workout.blocks[blockIndex];
  if (!block) return finish();
  if (alreadyAnnounced) return beginArmed(workout, blockIndex, stepIndex, now);
  const say = guidedSpeakLabel(block, stepIndex);
  return {
    state: {
      blockIndex,
      stepIndex,
      phase: "announce",
      endsAt: now + guidedAnnounceHoldMs(say),
      pausedRemainingMs: null,
      midpointFired: false,
      warningFired: false,
      previewFired: false,
      resumePhase: null,
    },
    effect: { bell: null, say },
  };
}

function advanceAfterRest(workout: Script, state: PlayerState, now: number): PlayerResult {
  const block = workout.blocks[state.blockIndex];
  const already = state.previewFired;
  if (block && state.stepIndex + 1 < guidedStepCount(block)) {
    return enterStep(workout, state.blockIndex, state.stepIndex + 1, now, already);
  }
  return enterStep(workout, state.blockIndex + 1, 0, now, already);
}

function afterWork(workout: Script, state: PlayerState, now: number): PlayerResult {
  const block = workout.blocks[state.blockIndex];
  if (!block) return enterStep(workout, state.blockIndex + 1, 0, now);
  if (block.rest_sec > 0) {
    const restState: PlayerState = {
      ...state,
      phase: "rest",
      endsAt: now + block.rest_sec * 1000,
      pausedRemainingMs: null,
      midpointFired: false,
      warningFired: false,
      previewFired: false,
      resumePhase: null,
    };
    return {
      state: restState,
      effect: { bell: "end", say: guidedRestAnnouncement(workout, restState) },
    };
  }
  return advanceAfterRest(workout, state, now);
}

export function startGuidedPlayer(workout: Script, now: number): PlayerResult {
  if (workout.blocks.length === 0) return { state: doneState(), effect: SILENT };
  return enterStep(workout, 0, 0, now);
}

export function reduceGuidedPlayer(
  workout: Script,
  state: PlayerState,
  event: PlayerEvent,
  now: number,
): PlayerResult {
  if (state.phase === "done") return unchanged(state);

  if (event.type === "pause") {
    if (
      state.phase !== "work" &&
      state.phase !== "rest" &&
      state.phase !== "ready" &&
      state.phase !== "announce"
    ) {
      return unchanged(state);
    }
    return {
      state: {
        ...state,
        phase: "paused",
        endsAt: null,
        pausedRemainingMs: state.endsAt == null ? null : Math.max(0, state.endsAt - now),
        resumePhase: state.phase,
      },
      effect: SILENT,
    };
  }

  if (event.type === "resume") {
    if (state.phase !== "paused" || state.resumePhase == null) return unchanged(state);
    return {
      state: {
        ...state,
        phase: state.resumePhase,
        endsAt: state.pausedRemainingMs == null ? null : now + state.pausedRemainingMs,
        pausedRemainingMs: null,
        resumePhase: null,
      },
      effect: SILENT,
    };
  }

  if (event.type === "midpoint") {
    if (state.phase !== "work" || state.midpointFired) return unchanged(state);
    const block = workout.blocks[state.blockIndex];
    const cue = block?.kind === "interval" ? block.rounds[state.stepIndex]?.midpoint_cue : null;
    if (!cue) return unchanged(state);
    return {
      state: { ...state, midpointFired: true },
      effect: { bell: null, say: cue },
    };
  }

  if (event.type === "warn") {
    const block = workout.blocks[state.blockIndex];
    if (state.phase !== "rest" || state.warningFired || state.endsAt == null) return unchanged(state);
    if (!block || block.rest_sec <= 10) return unchanged(state);
    const left = state.endsAt - now;
    if (left > GUIDED_REST_WARNING_MS || left < 400) return unchanged(state);
    return {
      state: { ...state, warningFired: true },
      effect: { bell: "warn", say: "Десять секунд" },
    };
  }

  if (event.type === "preview") {
    const block = workout.blocks[state.blockIndex];
    if (state.phase !== "rest" || state.previewFired || state.endsAt == null) return unchanged(state);
    if (!block || block.rest_sec <= 5) return unchanged(state);
    const left = state.endsAt - now;
    if (left > GUIDED_REST_PREVIEW_MS || left < 400) return unchanged(state);
    const say = guidedUpcomingSpeakLabel(workout, state);
    if (!say) return unchanged(state);
    return {
      state: { ...state, previewFired: true },
      effect: { bell: null, say },
    };
  }

  if (state.phase === "announce") {
    if (event.type === "expire" && (state.endsAt == null || now < state.endsAt)) return unchanged(state);
    if (event.type === "expire" || event.type === "complete") {
      return beginArmed(workout, state.blockIndex, state.stepIndex, now);
    }
    return unchanged(state);
  }

  if (state.phase === "ready") {
    if (event.type === "expire" && (state.endsAt == null || now < state.endsAt)) return unchanged(state);
    if (event.type === "expire" || event.type === "complete") return beginIntervalWork(workout, state, now);
    return unchanged(state);
  }

  if (event.type === "expire") {
    if ((state.phase !== "work" && state.phase !== "rest") || state.endsAt == null || now < state.endsAt) {
      return unchanged(state);
    }
    if (state.phase === "rest") return advanceAfterRest(workout, state, now);
    return afterWork(workout, state, now);
  }

  if (state.phase === "rest") return advanceAfterRest(workout, state, now);
  if (state.phase === "work") return afterWork(workout, state, now);
  return unchanged(state);
}
