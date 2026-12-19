"""Rules for a guided tape built from the coach's text.

A duration in the text has to become a timer. Rest is not invented: if the
coach did not write it, the tape is not ready and the coach has to be asked.
"""

from __future__ import annotations

import re

from app.schemas.guided_workout import GuidedBlock

REST_QUESTION = "В тексте нет отдыха. Сколько ставить таймер отдыха?"

_DURATION = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(минут(?:а|ы)?|мин|секунд(?:а|ы|у)?|сек)\b",
    re.IGNORECASE,
)
_REST_WORD = re.compile(r"отдых|перерыв|пауз|\brest\b", re.IGNORECASE)
_NO_REST = re.compile(r"без\s+(?:отдыха|перерыва|пауз)", re.IGNORECASE)
_WORD = re.compile(r"[a-zа-яё0-9]+", re.IGNORECASE)
_STOP = {
    "мин",
    "минут",
    "минута",
    "минуты",
    "сек",
    "секунд",
    "раунд",
    "раунда",
    "раундов",
    "раун",
    "упражнения",
    "упражнение",
}


def rest_is_waived(source_text: str) -> bool:
    return bool(_NO_REST.search(source_text or ""))


def rest_is_specified(source_text: str) -> bool:
    text = source_text or ""
    if rest_is_waived(text):
        return True
    if _REST_WORD.search(text):
        return True
    # Ответ на вопрос про отдых часто приходит отдельной строкой: «1 мин».
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) >= 2 and _only_duration(lines[-1]):
        return True
    return False


def duration_problems(source_text: str, blocks: list[GuidedBlock]) -> list[str]:
    problems: list[str] = []
    timed_lines = _work_duration_lines(source_text)
    for line, durations in timed_lines:
        matched = [block for block in blocks if _overlaps(line, block)]
        if not matched:
            missing = [
                seconds
                for seconds in durations
                if not any(block.kind == "interval" and block.work_sec == seconds for block in blocks)
            ]
            if missing:
                problems.append(
                    f"В тексте есть время «{line}», но для него нет таймера. "
                    "Такой блок должен быть interval с work_sec."
                )
            continue
        for block in matched:
            if block.kind != "interval" or block.work_sec is None:
                problems.append(
                    f"«{block.title}»: в тексте указано время, нужен таймер. "
                    "Блок open таймер не включает."
                )
            elif len(durations) == 1 and block.work_sec != durations[0]:
                problems.append(
                    f"«{block.title}»: в тексте {durations[0]} сек, а в блоке {block.work_sec} сек."
                )
    for block in blocks:
        spoken = f"{block.title} {block.cue}"
        seconds = _first_duration(spoken)
        if seconds is None or _REST_WORD.search(spoken):
            continue
        if block.kind != "interval" or block.work_sec is None:
            problems.append(
                f"«{block.title}»: в названии есть время, нужен таймер."
            )
    return _unique(problems)


def rest_problems(source_text: str, blocks: list[GuidedBlock]) -> list[str]:
    if rest_is_waived(source_text):
        return []
    if not rest_is_specified(source_text):
        return [REST_QUESTION]
    problems: list[str] = []
    for block in blocks:
        rounds = len(block.rounds or [])
        if block.kind == "interval" and rounds > 1 and block.rest_sec <= 0:
            problems.append(
                f"«{block.title}»: между раундами нужен отдых. Поставь rest_sec."
            )
    for block in blocks[:-1]:
        if block.rest_sec <= 0:
            problems.append(
                f"«{block.title}»: после блока нужен отдых. Поставь rest_sec."
            )
    return problems


def tape_problems(source_text: str, blocks: list[GuidedBlock]) -> list[str]:
    return duration_problems(source_text, blocks) + rest_problems(source_text, blocks)


def _work_duration_lines(source_text: str) -> list[tuple[str, list[int]]]:
    found: list[tuple[str, list[int]]] = []
    for raw in (source_text or "").splitlines():
        line = raw.strip()
        if not line or _NO_REST.search(line):
            continue
        seconds = _work_durations(line)
        if seconds:
            found.append((line, seconds))
    return found


def _work_durations(line: str) -> list[int]:
    found: list[int] = []
    for match in _DURATION.finditer(line):
        prefix = line[max(0, match.start() - 18) : match.start()]
        if _REST_WORD.search(prefix):
            continue
        seconds = _seconds(match)
        if seconds is not None:
            found.append(seconds)
    return found


def _first_duration(text: str) -> int | None:
    match = _DURATION.search(text or "")
    if not match:
        return None
    return _seconds(match)


def _seconds(match: re.Match[str]) -> int | None:
    amount = float(match.group(1).replace(",", "."))
    unit = match.group(2).casefold()
    seconds = amount * 60 if unit.startswith("мин") else amount
    rounded = int(round(seconds))
    return rounded if rounded > 0 else None


def _only_duration(line: str) -> bool:
    stripped = _DURATION.sub(" ", line)
    leftover = re.sub(r"[\s.,;:!?]+", "", stripped)
    return _first_duration(line) is not None and leftover == ""


def _overlaps(line: str, block: GuidedBlock) -> bool:
    line_stems = _stems(line)
    block_stems = _stems(f"{block.title} {block.cue}")
    return bool(line_stems & block_stems)


def _stems(text: str) -> set[str]:
    stems: set[str] = set()
    for word in _WORD.findall(text.casefold()):
        if word in _STOP or len(word) < 4:
            continue
        stems.add(word[:4])
    return stems


def _unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        result.append(item)
    return result
