"""Console imitation of the 30-day statistics screen (step 7).

The text has no charts: completion percentage, current streak, best streak
inside the 30-day window, and the done/scheduled count line.
"""

from datetime import date as Date, timedelta

from habit_store import create_habit, mark_day, get_logs_30, get_habit
from habit_metrics import completion_30, current_streak


def _parse_date(value):
    try:
        parsed = Date.fromisoformat(value)
    except ValueError:
        raise ValueError("date must be a valid ISO date string YYYY-MM-DD") from None
    if parsed.isoformat() != value:
        raise ValueError("date must be in YYYY-MM-DD format")
    return parsed


def _is_scheduled(habit, day):
    frequency = habit["frequency"]
    if frequency == "daily":
        return True
    if frequency == "weekdays":
        return day.weekday() < 5
    # custom_days: Monday = bit 0 ... Sunday = bit 6
    return bool(habit["days_mask"] & (1 << day.weekday()))


def _window(habit, today):
    end = _parse_date(today)
    start = max(end - timedelta(days=29), _parse_date(habit["created_at"]))
    return start, end


def _logs_by_date(habit_id, today):
    return {log["date"]: log for log in get_logs_30(habit_id, today)}


def _count_done_scheduled(habit, habit_id, today):
    """Same window/numerator/denominator as completion_30."""
    start, end = _window(habit, today)
    logs = _logs_by_date(habit_id, today)

    done = 0
    scheduled = 0
    day = start
    while day <= end:
        if _is_scheduled(habit, day):
            scheduled += 1
            log = logs.get(day.isoformat())
            if log is not None and log["status"] == "done":
                done += 1
        day += timedelta(days=1)
    return done, scheduled


def max_streak_30(habit_id, today):
    """Longest run of consecutive "done" days inside the 30-day window."""
    habit = get_habit(habit_id)
    if habit is None:
        return 0

    start, end = _window(habit, today)
    if start > end:
        return 0

    logs = _logs_by_date(habit_id, today)
    best = 0
    current = 0
    day = start
    while day <= end:
        log = logs.get(day.isoformat())
        if log is not None and log["status"] == "done":
            current += 1
            if current > best:
                best = current
        else:
            current = 0
        day += timedelta(days=1)
    return best


def render_stats(habit_id, today):
    """Return the 30-day statistics screen as a string."""
    habit = get_habit(habit_id)
    if habit is None:
        percent = 0
        streak = 0
        best = 0
        done, scheduled = 0, 0
    else:
        percent = completion_30(habit_id, today)
        streak = current_streak(habit_id, today)
        best = max_streak_30(habit_id, today)
        done, scheduled = _count_done_scheduled(habit, habit_id, today)

    return "\n".join(
        [
            f"Выполнение за 30 дней: {percent}%",
            f"Текущая серия: {streak} дней подряд",
            f"Лучшая серия за 30 дней: {best} дней",
            f"{done} из {scheduled} дней выполнено",
        ]
    )


if __name__ == "__main__":
    water = create_habit(
        title="Вода",
        frequency="daily",
        days_mask=127,
        created_at="2026-11-03",
    )
    day = Date(2026, 11, 24)
    for _ in range(10):
        mark_day(water["id"], day.isoformat(), "done")
        day += timedelta(days=1)

    p1_stats = render_stats(water["id"], "2026-12-03")
    print("P1", p1_stats)
    if completion_30(water["id"], "2026-12-03") != 33:
        raise AssertionError("P1 completion_30")
    if current_streak(water["id"], "2026-12-03") != 10:
        raise AssertionError("P1 current_streak")
    if max_streak_30(water["id"], "2026-12-03") != 10:
        raise AssertionError("P1 max_streak_30")

    # P2 expects 100% from 2 done / 2 scheduled days. With a 30-day window
    # that requires the window to contain only two Mon/Wed/Fri days, so the
    # demo habit is created on Monday 2026-11-30. The task's labels
    # (Dec 1 = Mon, Dec 3 = Wed) do not match the real 2026 calendar.
    reading = create_habit(
        title="Чтение",
        frequency="custom_days",
        days_mask=21,
        created_at="2026-11-30",
    )
    for date_string in ("2026-11-27", "2026-12-01", "2026-12-03"):
        mark_day(reading["id"], date_string, "done")
    mark_day(reading["id"], "2026-11-30", "done")  # scheduled Monday
    mark_day(reading["id"], "2026-12-02", "done")  # scheduled Wednesday

    p2_percent = completion_30(reading["id"], "2026-12-03")
    print("P2", p2_percent)
    if p2_percent != 100:
        raise AssertionError("P2 completion_30")

    # A created_at of Dec 2 gives the two-day window (Dec 2..Dec 3) that
    # P3 expects; including Dec 1 would make it 2 done out of 3.
    sleep = create_habit(
        title="Сон",
        frequency="daily",
        days_mask=127,
        created_at="2026-12-02",
    )
    mark_day(sleep["id"], "2026-12-02", "done")
    mark_day(sleep["id"], "2026-12-03", "done")

    p3_stats = render_stats(sleep["id"], "2026-12-03")
    print("P3", p3_stats)
    if completion_30(sleep["id"], "2026-12-03") != 100:
        raise AssertionError("P3 completion_30")
    if max_streak_30(sleep["id"], "2026-12-03") != 2:
        raise AssertionError("P3 max_streak_30")
    if "2 из 2 дней выполнено" not in p3_stats:
        raise AssertionError("P3 text")

    # Fresh habit with no scheduled days: exercises the 0/0 branch.
    empty = create_habit(
        title="Без дней",
        frequency="custom_days",
        days_mask=0,
        created_at="2026-12-03",
    )
    zero_stats = render_stats(empty["id"], "2026-12-03")
    if "0 из 0 дней выполнено" not in zero_stats:
        raise AssertionError("P3 zero days text")
    if "0%" not in zero_stats:
        raise AssertionError("P3 zero percent")

    # P4 uses the same "Вода" habit. P1 left 2026-11-30 done, so clear it
    # to keep the old November streak exactly 10 days.
    day = Date(2026, 11, 20)
    for _ in range(10):
        mark_day(water["id"], day.isoformat(), "done")
        day += timedelta(days=1)
    mark_day(water["id"], "2026-11-30", "skipped")
    mark_day(water["id"], "2026-12-01", "skipped")
    mark_day(water["id"], "2026-12-02", "skipped")
    mark_day(water["id"], "2026-12-03", "done")

    p4_best = max_streak_30(water["id"], "2026-12-03")
    print("P4", p4_best)
    if p4_best != 10:
        raise AssertionError("P4 max_streak_30")
    if current_streak(water["id"], "2026-12-03") != 1:
        raise AssertionError("P4 current_streak")
