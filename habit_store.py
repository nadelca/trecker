"""In-memory habit tracker storage (Python 3, standard library only).

Entities
--------
Habit:
    id (str, UUID), title (str, <= 40), frequency ("daily" | "weekdays" |
    "custom_days"), days_mask (int, 7 bits: Monday = bit 0 ... Sunday = bit 6),
    reminder_time ("HH:MM" | None), color (int 0..5, default 0),
    created_at (ISO date string).

DayLog:
    id (str, UUID), habit_id (str), date (ISO date string, no time),
    status ("done" | "skipped" | "not_marked", default "not_marked"),
    reason ("forgot" | "no_time" | "unwell" | "other" | None).
    (habit_id, date) is unique: inserting twice for the same day updates the
    existing log instead of creating a duplicate.
"""

import re
import uuid
from datetime import date as Date, timedelta

VALID_FREQUENCIES = ("daily", "weekdays", "custom_days")
VALID_STATUSES = ("done", "skipped", "not_marked")
VALID_REASONS = ("forgot", "no_time", "unwell", "other")

_REMINDER_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")


def _parse_date(value, field="date"):
    """Validate and parse an ISO date string (YYYY-MM-DD, no time part)."""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string in YYYY-MM-DD format")
    try:
        parsed = Date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be a valid date in YYYY-MM-DD format") from None
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be in YYYY-MM-DD format")
    return parsed


def _validate_title(title):
    if not isinstance(title, str):
        raise ValueError("title must be a string")
    if not title or len(title) > 40:
        raise ValueError("title must contain 1..40 characters")
    return title


def _validate_frequency(frequency):
    if frequency not in VALID_FREQUENCIES:
        raise ValueError(f"frequency must be one of {VALID_FREQUENCIES}")
    return frequency


def _validate_days_mask(days_mask):
    if not isinstance(days_mask, int) or isinstance(days_mask, bool):
        raise ValueError("days_mask must be an integer")
    if not 0 <= days_mask <= 127:
        raise ValueError("days_mask must be between 0 and 127 (7 bits)")
    return days_mask


def _validate_reminder_time(reminder_time):
    if reminder_time is None:
        return None
    if not isinstance(reminder_time, str) or not _REMINDER_RE.match(reminder_time):
        raise ValueError('reminder_time must be "HH:MM" or None')
    return reminder_time


def _validate_color(color):
    if not isinstance(color, int) or isinstance(color, bool):
        raise ValueError("color must be an integer")
    if not 0 <= color <= 5:
        raise ValueError("color must be between 0 and 5")
    return color


def _is_scheduled(habit, day):
    """Return True if the habit's schedule includes the given date."""
    frequency = habit["frequency"]
    if frequency == "daily":
        return True
    if frequency == "weekdays":
        return day.weekday() < 5
    # custom_days: Monday = bit 0 ... Sunday = bit 6
    return bool(habit["days_mask"] & (1 << day.weekday()))


class HabitStore:
    """In-memory storage backed by dictionaries."""

    def __init__(self):
        self._habits = {}
        self._logs = {}

    def create_habit(
        self,
        title,
        frequency,
        days_mask,
        reminder_time=None,
        color=0,
        created_at=None,
    ):
        title = _validate_title(title)
        frequency = _validate_frequency(frequency)
        days_mask = _validate_days_mask(days_mask)
        reminder_time = _validate_reminder_time(reminder_time)
        color = _validate_color(color)
        if created_at is None:
            created_at = Date.today().isoformat()
        else:
            created_at = _parse_date(created_at, "created_at").isoformat()

        habit = {
            "id": str(uuid.uuid4()),
            "title": title,
            "frequency": frequency,
            "days_mask": days_mask,
            "reminder_time": reminder_time,
            "color": color,
            "created_at": created_at,
        }
        self._habits[habit["id"]] = habit
        return dict(habit)

    def get_habit(self, habit_id):
        habit = self._habits.get(habit_id)
        return dict(habit) if habit is not None else None

    def update_habit(self, habit_id, **changes):
        habit = self._habits.get(habit_id)
        if habit is None:
            raise KeyError(f"habit not found: {habit_id}")

        allowed = {"title", "frequency", "days_mask", "reminder_time", "color"}
        unknown = set(changes) - allowed
        if unknown:
            raise ValueError(f"cannot update fields: {sorted(unknown)}")

        validators = {
            "title": _validate_title,
            "frequency": _validate_frequency,
            "days_mask": _validate_days_mask,
            "reminder_time": _validate_reminder_time,
            "color": _validate_color,
        }
        for field, value in changes.items():
            habit[field] = validators[field](value)
        return dict(habit)

    def delete_habit(self, habit_id):
        if habit_id not in self._habits:
            return False
        del self._habits[habit_id]
        for key in [key for key in self._logs if key[0] == habit_id]:
            del self._logs[key]
        return True

    def mark_day(self, habit_id, date, status, reason=None):
        if habit_id not in self._habits:
            raise KeyError(f"habit not found: {habit_id}")
        date = _parse_date(date).isoformat()
        if status not in VALID_STATUSES:
            raise ValueError(f"status must be one of {VALID_STATUSES}")
        if reason is not None and reason not in VALID_REASONS:
            raise ValueError(f"reason must be one of {VALID_REASONS} or None")

        key = (habit_id, date)
        existing = self._logs.get(key)
        if existing is not None:
            existing["status"] = status
            existing["reason"] = reason
            return dict(existing)

        log = {
            "id": str(uuid.uuid4()),
            "habit_id": habit_id,
            "date": date,
            "status": status,
            "reason": reason,
        }
        self._logs[key] = log
        return dict(log)

    def get_logs_30(self, habit_id, today):
        """Return all logs in the 30-day window ending at `today` (inclusive)."""
        end = _parse_date(today, "today")
        start = end - timedelta(days=29)
        start_s, end_s = start.isoformat(), end.isoformat()

        logs = [
            dict(log)
            for (log_habit_id, log_date), log in self._logs.items()
            if log_habit_id == habit_id and start_s <= log_date <= end_s
        ]
        logs.sort(key=lambda log: log["date"])
        return logs

    def current_streak(self, habit_id, today):
        """Consecutive "done" days ending today; a miss or empty mark resets it."""
        habit = self._habits.get(habit_id)
        if habit is None:
            raise KeyError(f"habit not found: {habit_id}")

        day = _parse_date(today, "today")
        created = Date.fromisoformat(habit["created_at"])
        streak = 0
        while day >= created:
            log = self._logs.get((habit_id, day.isoformat()))
            if log is None or log["status"] != "done":
                break
            streak += 1
            day -= timedelta(days=1)
        return streak

    def completion_30(self, habit_id, today):
        """Done / scheduled * 100 over the 30 days ending today, rounded."""
        habit = self._habits.get(habit_id)
        if habit is None:
            raise KeyError(f"habit not found: {habit_id}")

        end = _parse_date(today, "today")
        start = end - timedelta(days=29)
        created = Date.fromisoformat(habit["created_at"])

        scheduled = 0
        done = 0
        day = start
        while day <= end:
            if day >= created:
                if _is_scheduled(habit, day):
                    scheduled += 1
                log = self._logs.get((habit_id, day.isoformat()))
                if log is not None and log["status"] == "done":
                    done += 1
            day += timedelta(days=1)

        if scheduled == 0:
            return 0
        return round(done * 100 / scheduled)


# Default in-memory store plus module-level wrappers.
_default_store = HabitStore()


def create_habit(
    title, frequency, days_mask, reminder_time=None, color=0, created_at=None
):
    return _default_store.create_habit(
        title=title,
        frequency=frequency,
        days_mask=days_mask,
        reminder_time=reminder_time,
        color=color,
        created_at=created_at,
    )


def get_habit(habit_id):
    return _default_store.get_habit(habit_id)


def update_habit(habit_id, **changes):
    return _default_store.update_habit(habit_id, **changes)


def delete_habit(habit_id):
    return _default_store.delete_habit(habit_id)


def mark_day(habit_id, date, status, reason=None):
    return _default_store.mark_day(habit_id, date, status, reason=reason)


def get_logs_30(habit_id, today):
    return _default_store.get_logs_30(habit_id, today)


def current_streak(habit_id, today):
    return _default_store.current_streak(habit_id, today)


def completion_30(habit_id, today):
    return _default_store.completion_30(habit_id, today)


if __name__ == "__main__":
    habit = create_habit(title="Пить воду", frequency="daily", days_mask=127)
    habit = get_habit(habit["id"])
    print("P1", habit["title"], habit["frequency"])

    mark_day(habit["id"], "2026-12-03", "done")
    mark_day(habit["id"], "2026-12-03", "skipped")
    logs = get_logs_30(habit["id"], "2026-12-03")
    print("P2", len(logs), logs[0]["status"])

    delete_habit(habit["id"])
    logs = get_logs_30(habit["id"], "2026-12-03")
    print("P3", len(logs))
