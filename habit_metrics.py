"""Habit metrics built on top of the in-memory store from habit_store.py.

Both public functions return int and never print anything.
"""

from datetime import date as Date, timedelta

from habit_store import create_habit, get_habit, get_logs_30, mark_day


def _parse_iso_date(value):
    try:
        parsed = Date.fromisoformat(value)
    except ValueError:
        raise ValueError("date must be a valid ISO date string YYYY-MM-DD") from None
    if parsed.isoformat() != value:
        raise ValueError("date must be in YYYY-MM-DD format")
    return parsed


def _is_scheduled(habit, day):
    """Return True if the habit's schedule includes the given date."""
    frequency = habit["frequency"]
    if frequency == "daily":
        return True
    if frequency == "weekdays":
        return day.weekday() < 5
    # custom_days: Monday = bit 0 ... Sunday = bit 6
    return bool(habit["days_mask"] & (1 << day.weekday()))


def _logs_by_date(habit_id, end):
    return {log["date"]: log for log in get_logs_30(habit_id, end.isoformat())}


def current_streak(habit_id, today):
    """Consecutive "done" days ending at today. Missing/other status resets."""
    habit = get_habit(habit_id)
    if habit is None:
        return 0

    today_date = _parse_iso_date(today)
    created = Date.fromisoformat(habit["created_at"])
    if today_date < created:
        return 0

    logs = _logs_by_date(habit_id, today_date)
    window_start = today_date - timedelta(days=29)
    day = today_date
    streak = 0

    while day >= created:
        if day < window_start:
            # Extend the lookup to the previous 30-day window.
            logs = _logs_by_date(habit_id, day)
            window_start = day - timedelta(days=29)

        log = logs.get(day.isoformat())
        if log is None or log["status"] != "done":
            break
        streak += 1
        day -= timedelta(days=1)

    return streak


def completion_30(habit_id, today):
    """Done / scheduled * 100 over the 30 days ending today, rounded to int."""
    habit = get_habit(habit_id)
    if habit is None:
        return 0

    end = _parse_iso_date(today)
    start = end - timedelta(days=29)
    created = Date.fromisoformat(habit["created_at"])
    logs = _logs_by_date(habit_id, end)

    scheduled = 0
    done = 0
    day = max(start, created)
    while day <= end:
        if _is_scheduled(habit, day):
            scheduled += 1
            log = logs.get(day.isoformat())
            if log is not None and log["status"] == "done":
                done += 1
        day += timedelta(days=1)

    if scheduled == 0:
        return 0
    return int(round(done * 100 / scheduled))


if __name__ == "__main__":
    habit = create_habit(
        title="Пить воду",
        frequency="daily",
        days_mask=127,
        created_at="2026-11-27",
    )
    day = Date(2026, 11, 27)
    for _ in range(7):
        mark_day(habit["id"], day.isoformat(), "done")
        day += timedelta(days=1)
    print("P1", current_streak(habit["id"], "2026-12-03"))

    mark_day(habit["id"], "2026-12-04", "skipped")
    print("P2", current_streak(habit["id"], "2026-12-04"))

    habit3 = create_habit(
        title="Зарядка",
        frequency="weekdays",
        days_mask=127,
        created_at="2026-11-29",
    )
    day = Date(2026, 11, 29)
    for _ in range(5):
        mark_day(habit3["id"], day.isoformat(), "done")
        day += timedelta(days=1)
    print("P3", completion_30(habit3["id"], "2026-12-03"))
