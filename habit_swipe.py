"""Console imitation of a right swipe on the main screen (step 6).

handle_swipe_right() performs the idempotent "mark today as done" action.
swipe_effect() returns the values needed to refresh that row without a full
screen reload.
"""

from datetime import date as Date

from habit_store import create_habit, get_habit, mark_day, get_logs_30
from habit_metrics import completion_30, current_streak

# Result of the most recent swipe, consumed by swipe_effect() for its
# "changed" flag. Without a pending swipe, swipe_effect() performs one itself.
_last_swipe = {}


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


def handle_swipe_right(habit_id, today):
    """Mark today as done once; return 1 if written, otherwise 0."""
    habit = get_habit(habit_id)
    if habit is None:
        return 0

    try:
        day = _parse_date(today)
    except ValueError:
        return 0

    try:
        created = _parse_date(habit["created_at"])
    except ValueError:
        return 0

    if day < created or not _is_scheduled(habit, day):
        return 0

    key = (habit_id, day.isoformat())
    status = next(
        (
            log["status"]
            for log in get_logs_30(habit_id, day.isoformat())
            if log["date"] == day.isoformat()
        ),
        None,
    )

    changed = 0
    if status != "done":
        mark_day(habit_id, day.isoformat(), "done")
        changed = 1

    _last_swipe[key] = bool(changed)
    return changed


def _zero_effect():
    return {"percent": 0, "streak": 0, "changed": False}


def swipe_effect(habit_id, today):
    """Return updated row values after a swipe."""
    habit = get_habit(habit_id)
    if habit is None:
        return _zero_effect()

    try:
        day = _parse_date(today)
        created = _parse_date(habit["created_at"])
    except ValueError:
        return _zero_effect()

    key = (habit_id, day.isoformat())
    if day < created or not _is_scheduled(habit, day):
        _last_swipe.pop(key, None)
        return _zero_effect()

    if key in _last_swipe:
        changed = _last_swipe.pop(key)
    else:
        changed = handle_swipe_right(habit_id, day.isoformat()) == 1
        _last_swipe.pop(key, None)

    return {
        "percent": completion_30(habit_id, day.isoformat()),
        "streak": current_streak(habit_id, day.isoformat()),
        "changed": changed,
    }


if __name__ == "__main__":
    water = create_habit(
        title="Вода",
        frequency="daily",
        days_mask=127,
        created_at="2026-11-20",
    )
    print("P1", handle_swipe_right(water["id"], "2026-12-03"))
    logs = get_logs_30(water["id"], "2026-12-03")
    status = next(
        (log["status"] for log in logs if log["date"] == "2026-12-03"),
        None,
    )
    if status != "done":
        raise AssertionError("P1 not marked")
    print("P1E", swipe_effect(water["id"], "2026-12-03")["changed"])

    print("P2", handle_swipe_right(water["id"], "2026-12-03"))
    logs = get_logs_30(water["id"], "2026-12-03")
    status = next(
        (log["status"] for log in logs if log["date"] == "2026-12-03"),
        None,
    )
    if status != "done":
        raise AssertionError("P2 flipped to skipped")
    print("P2E", swipe_effect(water["id"], "2026-12-03")["changed"])

    weekdays = create_habit(
        title="По будням",
        frequency="weekdays",
        days_mask=0,
        created_at="2026-11-20",
    )
    print("P3", handle_swipe_right(weekdays["id"], "2026-12-05"))
    if get_logs_30(weekdays["id"], "2026-12-05"):
        raise AssertionError("P3 wrote on off-day")

    print("P4", handle_swipe_right("no-such-id", "2026-12-03"))
    print("P4E", swipe_effect("no-such-id", "2026-12-03"))
