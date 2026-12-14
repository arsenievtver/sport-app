/**
 * Run: pnpm dlx tsx packages/shared/src/guided-workout.player.test.ts
 */
import {
  describeGuidedBlock,
  GUIDED_PREP_MS,
  guidedRemainingSec,
  guidedUpcomingCue,
  reduceGuidedPlayer,
  spokenSetCue,
  startGuidedPlayer,
  type GuidedBlock,
  type PlayerState,
} from "./guided-workout";

function assert(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message);
}

const NOW = 1_000_000;

const interval: GuidedBlock = {
  kind: "interval",
  title: "Мешок",
  cue: "Мешок",
  work_sec: 10,
  rest_sec: 5,
  rounds: [{ cue: "Боковые" }, { cue: "Вольный", midpoint_cue: "Дальняя рука" }],
};

const sets: GuidedBlock = {
  kind: "sets",
  title: "Жим",
  cue: "Жим лёжа",
  rest_sec: 8,
  sets: [
    { reps: 15, load_kg: 20 },
    { reps: 12, load_kg: 22.5 },
  ],
};

const open: GuidedBlock = {
  kind: "open",
  title: "Груша",
  cue: "Груша",
  rest_sec: 0,
};

function play(blocks: GuidedBlock[], events: Array<{ type: "expire" | "complete" | "pause" | "resume" | "midpoint"; at: number }>) {
  let result = startGuidedPlayer({ blocks }, NOW);
  const trace = [{ phase: result.state.phase, say: result.effect.say, bell: result.effect.bell, step: result.state.stepIndex, block: result.state.blockIndex }];
  for (const event of events) {
    result = reduceGuidedPlayer({ blocks }, result.state, { type: event.type }, event.at);
    trace.push({
      phase: result.state.phase,
      say: result.effect.say,
      bell: result.effect.bell,
      step: result.state.stepIndex,
      block: result.state.blockIndex,
    });
  }
  return { result, trace };
}

const PREP = GUIDED_PREP_MS;
const WORK = 10_000;
const REST = 5_000;
const round2Work = NOW + PREP + WORK + REST + PREP;

const bag = play([interval], [
  { type: "expire", at: NOW + PREP },
  { type: "expire", at: NOW + PREP + WORK },
  { type: "expire", at: NOW + PREP + WORK + REST },
  { type: "expire", at: round2Work },
  { type: "midpoint", at: round2Work + 5_000 },
  { type: "expire", at: round2Work + WORK },
  { type: "expire", at: round2Work + WORK + REST },
]);

assert(bag.trace[0]?.phase === "ready" && bag.trace[0].bell === "prep" && bag.trace[0].say == null, "start is three prep beeps");
assert(bag.trace[1]?.phase === "work" && bag.trace[1].say === "Боковые" && bag.trace[1].bell === "go", "long beep starts the round");
assert(
  bag.trace[2]?.phase === "rest" &&
    bag.trace[2].say === "Отдых. После отдыха: Вольный" &&
    bag.trace[2].bell === "end",
  "round end starts rest and names the next round",
);
assert(bag.trace[6]?.say === "Отдых", "last rest has no next exercise");
assert(bag.trace[3]?.phase === "ready" && bag.trace[3].step === 1, "next round preps again");
assert(bag.trace[4]?.phase === "work" && bag.trace[4].say === "Вольный", "prep ends on the next cue");
assert(bag.trace[5]?.say === "Дальняя рука" && bag.trace[5].bell == null, "midpoint is speech without a bell");
assert(bag.trace[6]?.phase === "rest", "second round ends in rest");
assert(bag.trace[7]?.phase === "done" && bag.trace[7].say === "Конец" && bag.trace[7].bell === "finish", "last rest ends the session");

const startedEarly = startGuidedPlayer({ blocks: [interval] }, NOW).state;
const early = reduceGuidedPlayer({ blocks: [interval] }, startedEarly, { type: "expire" }, NOW + PREP - 1);
assert(early.state.phase === "ready" && early.effect.say == null, "expire before the long beep does nothing");

const skipped = play(
  [{ ...interval, rest_sec: 0, rounds: [{ cue: "Раз" }, { cue: "Два" }] }],
  [
    { type: "expire", at: NOW + PREP },
    { type: "complete", at: NOW + PREP + 1_000 },
  ],
);
assert(skipped.result.state.phase === "ready" && skipped.result.state.stepIndex === 1, "zero rest goes to the next prep");
const spoken = reduceGuidedPlayer(
  { blocks: [{ ...interval, rest_sec: 0, rounds: [{ cue: "Раз" }, { cue: "Два" }] }] },
  skipped.result.state,
  { type: "expire" },
  NOW + PREP + 1_000 + PREP,
);
assert(spoken.state.phase === "work" && spoken.effect.say === "Два", "next cue is spoken on the long beep");

const strength = play([sets, open], [
  { type: "complete", at: NOW + 1_000 },
  { type: "expire", at: NOW + 9_000 },
  { type: "complete", at: NOW + 20_000 },
  { type: "complete", at: NOW + 28_000 },
  { type: "complete", at: NOW + 40_000 },
]);
assert(strength.trace[0]?.say === "Жим лёжа, 20 кило, 15 раз", "set cue includes load and reps");
assert(strength.trace[1]?.phase === "rest", "finished set starts rest");
assert(strength.trace[2]?.say === "Жим лёжа, 22,5 кило, 12 раз", "next set is announced after rest");
assert(strength.trace[3]?.phase === "rest", "last set still rests");
assert(strength.trace[4]?.phase === "work" && strength.trace[4].say === "Груша" && strength.trace[4].block === 1, "after rest the open block starts");
assert(strength.trace[5]?.phase === "done", "open block ends on ready");

const started = startGuidedPlayer({ blocks: [interval] }, NOW);
const working = reduceGuidedPlayer({ blocks: [interval] }, started.state, { type: "expire" }, NOW + PREP);
const paused = reduceGuidedPlayer({ blocks: [interval] }, working.state, { type: "pause" }, NOW + PREP + 3_000);
assert(paused.state.phase === "paused" && paused.state.pausedRemainingMs === 7_000, "pause keeps the remaining time");
const resumed = reduceGuidedPlayer({ blocks: [interval] }, paused.state, { type: "resume" }, NOW + PREP + 8_000);
assert(resumed.state.phase === "work" && resumed.state.endsAt === NOW + PREP + 15_000, "resume continues the same round");
assert(guidedRemainingSec(paused.state, NOW + PREP + 8_000) === 7, "paused clock stays put");

const restState: PlayerState = reduceGuidedPlayer(
  { blocks: [interval] },
  working.state,
  { type: "expire" },
  NOW + PREP + 10_000,
).state;
assert(guidedUpcomingCue({ blocks: [interval] }, restState) === "Вольный", "rest screen names the next cue");

const minute: GuidedBlock = { ...interval, rest_sec: 30, rounds: [{ cue: "Раунд" }, { cue: "Следующий" }] };
const minuteWork = reduceGuidedPlayer(
  { blocks: [minute] },
  startGuidedPlayer({ blocks: [minute] }, NOW).state,
  { type: "expire" },
  NOW + PREP,
);
const minuteRest = reduceGuidedPlayer({ blocks: [minute] }, minuteWork.state, { type: "expire" }, NOW + PREP + 10_000);
const earlyWarn = reduceGuidedPlayer(
  { blocks: [minute] },
  minuteRest.state,
  { type: "warn" },
  (minuteRest.state.endsAt ?? 0) - 11_000,
);
assert(earlyWarn.state.warningFired === false && earlyWarn.effect.bell == null, "warning waits until ten seconds");
const warned = reduceGuidedPlayer(
  { blocks: [minute] },
  minuteRest.state,
  { type: "warn" },
  (minuteRest.state.endsAt ?? 0) - 9_000,
);
assert(warned.effect.bell === "warn" && warned.effect.say === "Десять секунд", "ten seconds left is a signal");
assert(warned.state.phase === "rest" && warned.state.warningFired, "warning does not end the rest");

assert(spokenSetCue(sets, sets.sets[1]) === "Жим лёжа, 22,5 кило, 12 раз", "half kilos use a comma");
assert(describeGuidedBlock(interval) === "2 × 0:10, отдых 0:05", "interval summary");
assert(describeGuidedBlock(open) === "пока не скажешь «готово»", "open summary");

const twice = reduceGuidedPlayer({ blocks: [interval] }, bag.result.state, { type: "midpoint" }, NOW);
assert(twice.state === bag.result.state, "midpoint after the session does not move state");

console.log("guided-workout player: ok");
