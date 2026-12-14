from datetime import date, timedelta

from app.services.workout_streak import (
    compute_best_streak_weeks,
    compute_current_streak_weeks,
    compute_medal_progress_percent,
    medal_stack_count,
    next_medal_threshold,
    record_plan_change,
    resolve_plan_for_week,
    sum_streak_workout_credit,
)


def _monday() -> date:
    today = date(2026, 8, 15)  # Saturday
    return today - timedelta(days=today.weekday())


def _weeks(*rows: tuple[int, int, int]) -> list[tuple[date, int, int]]:
    """Build (week_start, count, target) from (weeks_ago, count, target)."""
    current = _monday()
    return [(current - timedelta(weeks=ago), count, target) for ago, count, target in rows]


class TestComputeCurrentStreak:
    def test_counts_met_weeks_including_current(self):
        current = _monday()
        weeks = _weeks((3, 0, 2), (2, 2, 2), (1, 2, 2), (0, 2, 2))
        assert compute_current_streak_weeks(weeks, current_week_start=current) == 3

    def test_skips_unfinished_current_week(self):
        current = _monday()
        weeks = _weeks((2, 2, 2), (1, 2, 2), (0, 1, 2))
        assert compute_current_streak_weeks(weeks, current_week_start=current) == 2

    def test_break_resets_current(self):
        current = _monday()
        weeks = _weeks((3, 2, 2), (2, 0, 2), (1, 2, 2), (0, 2, 2))
        assert compute_current_streak_weeks(weeks, current_week_start=current) == 2

    def test_past_weeks_keep_old_plan_after_increase(self):
        """Plan rose to 3 this week; past weeks with 2 still count under old target 2."""
        current = _monday()
        weeks = _weeks((2, 2, 2), (1, 2, 2), (0, 1, 3))
        assert compute_current_streak_weeks(weeks, current_week_start=current) == 2

    def test_past_weeks_not_rescued_by_plan_decrease(self):
        """Plan fell to 2 this week; past week with 2 under old target 3 stays unmet."""
        current = _monday()
        weeks = _weeks((2, 3, 3), (1, 2, 3), (0, 2, 2))
        assert compute_current_streak_weeks(weeks, current_week_start=current) == 1


class TestComputeBestStreak:
    def test_best_survives_break(self):
        current = _monday()
        weeks = _weeks(
            (5, 2, 2),
            (4, 2, 2),
            (3, 2, 2),
            (2, 0, 2),
            (1, 2, 2),
            (0, 1, 2),
        )
        assert compute_best_streak_weeks(weeks, current_week_start=current) == 3
        assert compute_current_streak_weeks(weeks, current_week_start=current) == 1


class TestPlanHistory:
    def test_resolve_falls_back_without_history(self):
        week = _monday()
        assert resolve_plan_for_week([], week, fallback=3) == 3

    def test_resolve_uses_latest_entry_on_or_before_week(self):
        current = _monday()
        history = record_plan_change(
            [],
            previous_workouts_per_week=2,
            new_workouts_per_week=3,
            effective_week_start=current,
        )
        assert resolve_plan_for_week(history, current - timedelta(weeks=1), fallback=3) == 2
        assert resolve_plan_for_week(history, current, fallback=2) == 3

    def test_same_week_change_replaces_entry(self):
        current = _monday()
        history = record_plan_change(
            [],
            previous_workouts_per_week=2,
            new_workouts_per_week=3,
            effective_week_start=current,
        )
        history = record_plan_change(
            history,
            previous_workouts_per_week=3,
            new_workouts_per_week=4,
            effective_week_start=current,
        )
        assert resolve_plan_for_week(history, current, fallback=2) == 4
        assert sum(1 for item in history if item["from"] == current.isoformat()) == 1


class TestMedalProgressPercent:
    def test_first_workout_fills_one_eighth(self):
        assert (
            compute_medal_progress_percent(
                workouts_done=1,
                next_threshold_weeks=4,
                workouts_per_week=2,
            )
            == 12
        )

    def test_plan_three_first_workout_is_one_twelfth(self):
        assert (
            compute_medal_progress_percent(
                workouts_done=1,
                next_threshold_weeks=4,
                workouts_per_week=3,
            )
            == 8
        )

    def test_credit_keeps_old_week_targets_after_plan_hike(self):
        current = _monday()
        weeks = _weeks((2, 2, 2), (1, 2, 2), (0, 1, 3))
        streak = compute_current_streak_weeks(weeks, current_week_start=current)
        assert streak == 2
        done = sum_streak_workout_credit(
            weeks,
            current_streak_weeks=streak,
            current_week_start=current,
            current_week_met=False,
        )
        # Two past weeks at plan 2 + one workout this week under plan 3.
        assert done == 5
        assert (
            compute_medal_progress_percent(
                workouts_done=done,
                next_threshold_weeks=4,
                workouts_per_week=3,
            )
            == 42
        )

    def test_caps_at_100(self):
        assert (
            compute_medal_progress_percent(
                workouts_done=8,
                next_threshold_weeks=4,
                workouts_per_week=2,
            )
            == 100
        )


class TestMedalHelpers:
    def test_thresholds_and_stacks(self):
        assert next_medal_threshold(0) == 4
        assert next_medal_threshold(4) == 12
        assert next_medal_threshold(52) == 56
        assert medal_stack_count(15 * 4, 4) == 15
        assert medal_stack_count(65, 52) == 1
        assert medal_stack_count(104, 52) == 2
        assert medal_stack_count(3, 4) == 0
