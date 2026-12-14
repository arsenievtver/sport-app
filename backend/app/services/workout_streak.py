"""Weekly workout streak: consecutive weeks meeting the plan for that week."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any


@dataclass(frozen=True)
class MedalTier:
    id: str
    weeks_required: int
    title: str


MEDAL_TIERS: tuple[MedalTier, ...] = (
    MedalTier(id="streak-1m", weeks_required=4, title="1 месяц"),
    MedalTier(id="streak-3m", weeks_required=12, title="3 месяца"),
    MedalTier(id="streak-6m", weeks_required=26, title="6 месяцев"),
    MedalTier(id="streak-12m", weeks_required=52, title="1 год"),
)

# How far back we look when computing streak / best.
STREAK_HISTORY_WEEKS = 156

# Seed date for the first plan-history entry (a Monday).
_PLAN_HISTORY_EPOCH = date(1970, 1, 5)

# week_start, workouts_count, plan_target_for_that_week
WeekStat = tuple[date, int, int]


def normalize_plan_history(raw: Any) -> list[dict[str, Any]]:
    """Return sorted unique plan-history entries: {from: ISO date, workouts_per_week: int}."""
    if not isinstance(raw, list):
        return []
    parsed: list[tuple[date, int]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        from_raw = item.get("from")
        workouts = item.get("workouts_per_week")
        if from_raw is None or workouts is None:
            continue
        try:
            from_date = date.fromisoformat(str(from_raw))
            target = max(1, int(workouts))
        except (TypeError, ValueError):
            continue
        parsed.append((from_date, target))
    parsed.sort(key=lambda pair: pair[0])
    # Keep last entry per date (later edits same week win).
    by_date: dict[date, int] = {}
    for from_date, target in parsed:
        by_date[from_date] = target
    return [
        {"from": from_date.isoformat(), "workouts_per_week": target}
        for from_date, target in sorted(by_date.items())
    ]


def resolve_plan_for_week(
    history: list[dict[str, Any]],
    week_start: date,
    *,
    fallback: int,
) -> int:
    """Plan target that applied on this week (latest history entry with from <= week_start)."""
    fallback = max(1, fallback)
    entries = normalize_plan_history(history)
    if not entries:
        return fallback
    chosen = fallback
    for entry in entries:
        from_date = date.fromisoformat(entry["from"])
        if from_date <= week_start:
            chosen = int(entry["workouts_per_week"])
        else:
            break
    return max(1, chosen)


def record_plan_change(
    history: Any,
    *,
    previous_workouts_per_week: int,
    new_workouts_per_week: int,
    effective_week_start: date,
) -> list[dict[str, Any]]:
    """Append a plan change starting at effective_week_start; seed past if history empty."""
    previous = max(1, previous_workouts_per_week)
    new = max(1, new_workouts_per_week)
    if previous == new:
        return normalize_plan_history(history)

    entries = normalize_plan_history(history)
    if not entries:
        entries = [
            {
                "from": _PLAN_HISTORY_EPOCH.isoformat(),
                "workouts_per_week": previous,
            }
        ]
    # Replace any same-week entry so mid-week tweaks don't stack duplicates.
    entries = [entry for entry in entries if entry["from"] != effective_week_start.isoformat()]
    entries.append(
        {
            "from": effective_week_start.isoformat(),
            "workouts_per_week": new,
        }
    )
    return normalize_plan_history(entries)


def compute_current_streak_weeks(
    weeks_asc: list[WeekStat],
    *,
    current_week_start: date,
) -> int:
    """Count consecutive plan-met weeks ending at/near the current week.

    Each week is judged against its own plan target. Current week counts only
    if already met; otherwise it is skipped and does not break the streak.
    """
    streak = 0
    for week_start, count, target in reversed(weeks_asc):
        if target <= 0:
            break
        met = count >= target
        if week_start == current_week_start:
            if met:
                streak += 1
            continue
        if met:
            streak += 1
        else:
            break
    return streak


def compute_best_streak_weeks(
    weeks_asc: list[WeekStat],
    *,
    current_week_start: date,
) -> int:
    """Longest consecutive run of plan-met weeks (each week vs its own target).

    An unfinished current week (not yet met) does not reset a run that ends
    on the previous week — it simply ends the scan.
    """
    best = 0
    run = 0
    for week_start, count, target in weeks_asc:
        if target <= 0:
            run = 0
            continue
        met = count >= target
        if met:
            run += 1
            best = max(best, run)
        elif week_start == current_week_start:
            break
        else:
            run = 0
    return best


def next_medal_threshold(current_streak_weeks: int) -> int:
    """Next week count the athlete is aiming for (medal unlock or next stack)."""
    for tier in MEDAL_TIERS:
        if current_streak_weeks < tier.weeks_required:
            return tier.weeks_required
    # All base medals earned on current streak — next 1-month stack.
    month = MEDAL_TIERS[0].weeks_required
    return ((current_streak_weeks // month) + 1) * month


def medal_stack_count(streak_weeks: int, weeks_required: int) -> int:
    if weeks_required <= 0 or streak_weeks < weeks_required:
        return 0
    return streak_weeks // weeks_required


def sum_streak_workout_credit(
    weeks_asc: list[WeekStat],
    *,
    current_streak_weeks: int,
    current_week_start: date,
    current_week_met: bool,
) -> int:
    """Workouts credited toward the medal bar for the current streak segment.

    Completed streak weeks contribute that week's plan target; an unfinished
    current week contributes its actual workout count.
    """
    credit = 0
    remaining = current_streak_weeks
    for week_start, count, target in reversed(weeks_asc):
        if week_start == current_week_start:
            if current_week_met:
                credit += max(1, target)
                remaining -= 1
            else:
                credit += max(0, count)
            continue
        if remaining <= 0:
            break
        credit += max(1, target)
        remaining -= 1
    return credit


def compute_medal_progress_percent(
    *,
    workouts_done: int,
    next_threshold_weeks: int,
    workouts_per_week: int,
) -> int:
    """Progress bar fill toward the next medal (current plan × threshold weeks)."""
    if next_threshold_weeks <= 0 or workouts_per_week <= 0:
        return 100

    workouts_target = next_threshold_weeks * workouts_per_week
    return min(100, round(max(0, workouts_done) / workouts_target * 100))
