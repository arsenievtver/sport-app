/**
 * Run: pnpm dlx tsx packages/shared/src/guided-workout.player.test.ts
 */
import {
  describeGuidedBlock,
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

const bag = play([interval], [
  { type: "expire", at: NOW + 10_000 },
  { type: "expire", at: NOW + 15_000 },
  { type: "midpoint", at: NOW + 20_000 },
  { type: "expire", at: NOW + 25_000 },
  { type: "expire", at: NOW + 30_000 },
]);

assert(bag.trace[0]?.say === "Боковые" && bag.trace[0].phase === "work", "start speaks the first round");
assert(bag.trace[1]?.phase === "rest" && bag.trace[1].say === "Отдых", "round end starts rest");
assert(bag.trace[2]?.phase === "work" && bag.trace[2].say === "Вольный" && bag.trace[2].step === 1, "rest end starts the next round");
assert(bag.trace[3]?.say === "Дальняя рука" && bag.trace[3].bell === false, "midpoint is speech without a bell");
assert(bag.trace[4]?.phase === "rest", "second round ends in rest");
assert(bag.trace[5]?.phase === "done" && bag.trace[5].say === "Конец", "last rest ends the session");

const early = reduceGuidedPlayer({ blocks: [interval] }, startGuidedPlayer({ blocks: [interval] }, NOW).state, { type: "expire" }, NOW + 9_999);
assert(early.state.phase === "work" && early.effect.say == null, "expire before the bell does nothing");

const skipped = play(
  [{ ...interval, rest_sec: 0, rounds: [{ cue: "Раз" }, { cue: "Два" }] }],
  [{ type: "complete", at: NOW + 1_000 }],
);
assert(skipped.result.state.phase === "work" && skipped.result.state.stepIndex === 1, "zero rest jumps to the next round");
assert(skipped.result.effect.say === "Два", "next cue is spoken immediately");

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
const paused = reduceGuidedPlayer({ blocks: [interval] }, started.state, { type: "pause" }, NOW + 3_000);
assert(paused.state.phase === "paused" && paused.state.pausedRemainingMs === 7_000, "pause keeps the remaining time");
const resumed = reduceGuidedPlayer({ blocks: [interval] }, paused.state, { type: "resume" }, NOW + 8_000);
assert(resumed.state.phase === "work" && resumed.state.endsAt === NOW + 15_000, "resume continues the same round");
assert(guidedRemainingSec(paused.state, NOW + 8_000) === 7, "paused clock stays put");

const restState: PlayerState = reduceGuidedPlayer(
  { blocks: [interval] },
  started.state,
  { type: "expire" },
  NOW + 10_000,
).state;
assert(guidedUpcomingCue({ blocks: [interval] }, restState) === "Вольный", "rest screen names the next cue");

assert(spokenSetCue(sets, sets.sets[1]) === "Жим лёжа, 22,5 кило, 12 раз", "half kilos use a comma");
assert(describeGuidedBlock(interval) === "2 × 0:10, отдых 0:05", "interval summary");
assert(describeGuidedBlock(open) === "пока не скажешь «готово»", "open summary");

const twice = reduceGuidedPlayer({ blocks: [interval] }, bag.result.state, { type: "midpoint" }, NOW);
assert(twice.state === bag.result.state, "midpoint after the session does not move state");

console.log("guided-workout player: ok");
