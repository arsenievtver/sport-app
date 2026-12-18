/**
 * Run: pnpm dlx tsx packages/shared/src/guided-workout.player.test.ts
 */
import {
  describeGuidedBlock,
  GUIDED_PREP_MS,
  guidedAnnounceHoldMs,
  guidedRemainingSec,
  guidedSpeakLabel,
  guidedUpcomingCue,
  reduceGuidedPlayer,
  spokenSetCue,
  startGuidedPlayer,
  type GuidedBlock,
  type PlayerEvent,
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
  title: "Жим лёжа с гантелями на горизонтальной скамье",
  cue: "Жим лёжа с гантелями на горизонтальной скамье",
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

function play(
  blocks: GuidedBlock[],
  events: Array<{ type: PlayerEvent["type"]; at: number }>,
) {
  let result = startGuidedPlayer({ blocks }, NOW);
  const trace = [
    {
      phase: result.state.phase,
      say: result.effect.say,
      bell: result.effect.bell,
      step: result.state.stepIndex,
      block: result.state.blockIndex,
    },
  ];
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
const A1 = guidedAnnounceHoldMs("Боковые");
const A2 = guidedAnnounceHoldMs("Вольный");
const round2Ready = NOW + A1 + PREP + WORK + REST + A2;
const round2Work = round2Ready + PREP;

const bag = play([interval], [
  { type: "expire", at: NOW + A1 },
  { type: "expire", at: NOW + A1 + PREP },
  { type: "expire", at: NOW + A1 + PREP + WORK },
  { type: "expire", at: NOW + A1 + PREP + WORK + REST },
  { type: "expire", at: round2Ready },
  { type: "expire", at: round2Work },
  { type: "midpoint", at: round2Work + 5_000 },
  { type: "expire", at: round2Work + WORK },
  { type: "expire", at: round2Work + WORK + REST },
]);

assert(bag.trace[0]?.phase === "announce" && bag.trace[0].say === "Боковые" && bag.trace[0].bell == null, "start speaks first");
assert(bag.trace[1]?.phase === "ready" && bag.trace[1].bell === "prep" && bag.trace[1].say == null, "then race start");
assert(bag.trace[2]?.phase === "work" && bag.trace[2].say == null && bag.trace[2].bell === "go", "long beep starts work without re-saying");
assert(
  bag.trace[3]?.phase === "rest" &&
    bag.trace[3].say === "Отдых. После отдыха: Вольный" &&
    bag.trace[3].bell === "end",
  "round end names the next round",
);
assert(bag.trace[4]?.phase === "announce" && bag.trace[4].say === "Вольный", "short rest has no preview — announce after");
assert(bag.trace[5]?.phase === "ready" && bag.trace[5].step === 1, "next round preps after announce");
assert(bag.trace[6]?.phase === "work" && bag.trace[6].say == null, "work starts silent after race");
assert(bag.trace[7]?.say === "Дальняя рука" && bag.trace[7].bell == null, "midpoint is speech without a bell");
assert(bag.trace[8]?.phase === "rest" && bag.trace[8].say === "Отдых", "last rest has no next exercise");
assert(bag.trace[9]?.phase === "done" && bag.trace[9].say === "Конец" && bag.trace[9].bell === "finish", "last rest ends the session");

const startedEarly = startGuidedPlayer({ blocks: [interval] }, NOW).state;
const afterAnnounce = reduceGuidedPlayer({ blocks: [interval] }, startedEarly, { type: "expire" }, NOW + A1);
assert(afterAnnounce.state.phase === "ready", "announce ends into ready");
const early = reduceGuidedPlayer({ blocks: [interval] }, afterAnnounce.state, { type: "expire" }, NOW + A1 + PREP - 1);
assert(early.state.phase === "ready" && early.effect.say == null, "expire before the long beep does nothing");

const zeroRest = [{ ...interval, rest_sec: 0, rounds: [{ cue: "Раз" }, { cue: "Два" }] }];
const A_RAZ = guidedAnnounceHoldMs("Раз");
const A_DVA = guidedAnnounceHoldMs("Два");
const skipped = play(zeroRest, [
  { type: "expire", at: NOW + A_RAZ },
  { type: "expire", at: NOW + A_RAZ + PREP },
  { type: "complete", at: NOW + A_RAZ + PREP + 1_000 },
]);
assert(skipped.result.state.phase === "announce" && skipped.result.state.stepIndex === 1, "zero rest announces the next round");
assert(skipped.result.effect.say === "Два", "next cue is spoken before the race");
const armed = reduceGuidedPlayer(
  { blocks: zeroRest },
  skipped.result.state,
  { type: "expire" },
  NOW + A_RAZ + PREP + 1_000 + A_DVA,
);
assert(armed.state.phase === "ready" && armed.effect.bell === "prep", "race follows the announce");

const set1Say = "Жим лёжа с гантелями на горизонтальной скамье, 20 кило, 15 раз";
const set2Say = "Жим лёжа с гантелями на горизонтальной скамье, 22,5 кило, 12 раз";
const A_SET1 = guidedAnnounceHoldMs(set1Say);
const A_SET2 = guidedAnnounceHoldMs(set2Say);
const A_OPEN = guidedAnnounceHoldMs("Груша");
const strength = play([sets, open], [
  { type: "expire", at: NOW + A_SET1 },
  { type: "complete", at: NOW + 20_000 },
  { type: "expire", at: NOW + 28_000 },
  { type: "expire", at: NOW + 28_000 + A_SET2 },
  { type: "complete", at: NOW + 50_000 },
  { type: "expire", at: NOW + 58_000 },
  { type: "expire", at: NOW + 58_000 + A_OPEN },
  { type: "complete", at: NOW + 70_000 },
]);
assert(strength.trace[0]?.phase === "announce" && strength.trace[0].say === set1Say, "set cue spoken first");
assert(strength.trace[1]?.phase === "work" && strength.trace[1].bell === "start" && strength.trace[1].say == null, "race after announce");
assert(
  strength.trace[2]?.phase === "rest" &&
    strength.trace[2].say === `Отдых. После отдыха: ${set2Say}`,
  "finished set starts rest and names the next set",
);
assert(strength.trace[3]?.phase === "announce" && strength.trace[3].say === set2Say, "next set announced after short rest");
assert(strength.trace[4]?.phase === "work" && strength.trace[4].bell === "start", "race for second set");
assert(strength.trace[5]?.phase === "rest", "last set still rests");
assert(strength.trace[6]?.phase === "announce" && strength.trace[6].say === "Груша", "open block announced");
assert(strength.trace[7]?.phase === "work" && strength.trace[7].block === 1, "open block starts after race");
assert(strength.trace[8]?.phase === "done", "open block ends on ready");

const started = startGuidedPlayer({ blocks: [interval] }, NOW);
const announced = reduceGuidedPlayer({ blocks: [interval] }, started.state, { type: "expire" }, NOW + A1);
const working = reduceGuidedPlayer({ blocks: [interval] }, announced.state, { type: "expire" }, NOW + A1 + PREP);
const paused = reduceGuidedPlayer({ blocks: [interval] }, working.state, { type: "pause" }, NOW + A1 + PREP + 3_000);
assert(paused.state.phase === "paused" && paused.state.pausedRemainingMs === 7_000, "pause keeps the remaining time");
const resumed = reduceGuidedPlayer({ blocks: [interval] }, paused.state, { type: "resume" }, NOW + A1 + PREP + 8_000);
assert(resumed.state.phase === "work" && resumed.state.endsAt === NOW + A1 + PREP + 15_000, "resume continues the same round");
assert(guidedRemainingSec(paused.state, NOW + A1 + PREP + 8_000) === 7, "paused clock stays put");

const restState: PlayerState = reduceGuidedPlayer(
  { blocks: [interval] },
  working.state,
  { type: "expire" },
  NOW + A1 + PREP + 10_000,
).state;
assert(guidedUpcomingCue({ blocks: [interval] }, restState) === "Вольный", "rest screen names the next cue");

const minute: GuidedBlock = { ...interval, rest_sec: 30, rounds: [{ cue: "Раунд" }, { cue: "Следующий" }] };
const minuteA = guidedAnnounceHoldMs(guidedSpeakLabel(minute, 0));
const minuteAnnounced = reduceGuidedPlayer(
  { blocks: [minute] },
  startGuidedPlayer({ blocks: [minute] }, NOW).state,
  { type: "expire" },
  NOW + minuteA,
);
const minuteWork = reduceGuidedPlayer(
  { blocks: [minute] },
  minuteAnnounced.state,
  { type: "expire" },
  NOW + minuteA + PREP,
);
const minuteRest = reduceGuidedPlayer({ blocks: [minute] }, minuteWork.state, { type: "expire" }, NOW + minuteA + PREP + 10_000);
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
const previewed = reduceGuidedPlayer(
  { blocks: [minute] },
  warned.state,
  { type: "preview" },
  (minuteRest.state.endsAt ?? 0) - 4_500,
);
assert(previewed.effect.say === "Следующий" && previewed.effect.bell == null, "five seconds left names the next round");
assert(previewed.state.previewFired, "preview is remembered");
const afterPreviewRest = reduceGuidedPlayer(
  { blocks: [minute] },
  previewed.state,
  { type: "expire" },
  minuteRest.state.endsAt ?? 0,
);
assert(afterPreviewRest.state.phase === "ready" && afterPreviewRest.effect.bell === "prep", "preview skips a second announce");
assert(afterPreviewRest.effect.say == null, "race starts without re-saying");

assert(
  spokenSetCue(sets, sets.sets[1]) ===
    "Жим лёжа с гантелями на горизонтальной скамье, 22,5 кило, 12 раз",
  "half kilos use a comma",
);
assert(describeGuidedBlock(interval) === "2 × 0:10, отдых 0:05", "interval summary");
assert(describeGuidedBlock(open) === "пока не скажешь «готово»", "open summary");
assert(guidedSpeakLabel(minute, 1) === "Следующий", "round cue is spoken as-is");
assert(
  guidedSpeakLabel(sets, 0) === set1Say,
  "set announce keeps the full coach cue",
);

const twice = reduceGuidedPlayer({ blocks: [interval] }, bag.result.state, { type: "midpoint" }, NOW);
assert(twice.state === bag.result.state, "midpoint after the session does not move state");

console.log("guided-workout player: ok");
