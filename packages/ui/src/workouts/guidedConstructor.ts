import type { GuidedBlock, GuidedRound, GuidedSet } from "@sport-app/shared";

export type GuidedBlockKind = GuidedBlock["kind"];

export function emptyGuidedBlock(kind: GuidedBlockKind, title = ""): GuidedBlock {
  const cue = title.trim() || "Упражнение";
  const name = title.trim() || "Упражнение";
  if (kind === "interval") {
    return {
      kind,
      title: name,
      cue,
      rest_sec: 60,
      work_sec: 120,
      rounds: [{ cue }],
    };
  }
  if (kind === "sets") {
    return {
      kind,
      title: name,
      cue,
      rest_sec: 120,
      sets: [{ reps: 10 }],
    };
  }
  return { kind: "open", title: name, cue, rest_sec: 0 };
}

export function changeGuidedBlockKind(block: GuidedBlock, kind: GuidedBlockKind): GuidedBlock {
  if (block.kind === kind) return block;
  const next = emptyGuidedBlock(kind, block.title);
  return {
    ...next,
    title: block.title,
    cue: block.cue,
    detail: block.detail,
    rest_sec: block.rest_sec,
  };
}

export function secondsToMinutesInput(sec: number): string {
  const minutes = sec / 60;
  if (Number.isInteger(minutes)) return String(minutes);
  return String(Math.round(minutes * 10) / 10);
}

export function minutesInputToSeconds(value: string, minSec: number, maxSec: number): number | null {
  const parsed = Number(value.trim().replace(",", "."));
  if (!Number.isFinite(parsed)) return null;
  const seconds = Math.round(parsed * 60);
  if (seconds < minSec || seconds > maxSec) return null;
  return seconds;
}

export function validateGuidedConstructor(title: string, blocks: GuidedBlock[]): string | null {
  if (!title.trim()) return "Укажите название";
  if (blocks.length === 0) return "Добавьте хотя бы один блок";
  if (blocks.length > 40) return "Не больше 40 блоков";
  for (const [index, block] of blocks.entries()) {
    const n = index + 1;
    if (!block.title.trim() || !block.cue.trim()) return `Блок ${n}: нужны название и фраза`;
    if (block.title.trim().length > 200 || block.cue.trim().length > 200) {
      return `Блок ${n}: название и фраза не длиннее 200 символов`;
    }
    if (block.rest_sec < 0 || block.rest_sec > 900) return `Блок ${n}: отдых от 0 до 15 минут`;
    if (block.kind === "interval") {
      if (block.work_sec < 5 || block.work_sec > 3600) {
        return `Блок ${n}: работа от 5 секунд до 60 минут`;
      }
      if (block.rounds.length === 0) return `Блок ${n}: нужен хотя бы один раунд`;
      if (block.rounds.length > 30) return `Блок ${n}: не больше 30 раундов`;
      if (block.rounds.some((round) => !round.cue.trim())) return `Блок ${n}: у раунда нужна фраза`;
    }
    if (block.kind === "sets") {
      if (block.sets.length === 0) return `Блок ${n}: нужен хотя бы один подход`;
      if (block.sets.length > 20) return `Блок ${n}: не больше 20 подходов`;
      if (block.sets.some((set) => set.reps < 1)) return `Блок ${n}: в подходе нужны повторы`;
    }
  }
  return null;
}

export function cleanGuidedBlocks(blocks: GuidedBlock[]): GuidedBlock[] {
  return blocks.map((block) => {
    const title = block.title.trim();
    const cue = block.cue.trim();
    if (block.kind === "interval") {
      const rounds: GuidedRound[] = block.rounds.map((round) => ({
        cue: round.cue.trim(),
        midpoint_cue: round.midpoint_cue?.trim() || null,
      }));
      return { ...block, title, cue, rounds };
    }
    if (block.kind === "sets") {
      const sets: GuidedSet[] = block.sets.map((set) => ({
        reps: set.reps,
        load_kg: set.load_kg && set.load_kg > 0 ? set.load_kg : null,
        note: set.note?.trim() || null,
      }));
      return { ...block, title, cue, sets };
    }
    return { ...block, title, cue };
  });
}
