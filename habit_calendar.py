"""Console imitation of the habit calendar / day-marking screen (step 5).

The grid is rendered as text rows. Tapping only computes the next status;
the caller is responsible for writing it to the store.
"""

from datetime import date as Date, timedelta

from habit_store import create_habit, get_habit, mark_day, get_logs_30

SKIP_REASONS = ["forgot", "no_time", "unwell", "other"]


def _parse_date(value):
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


def _format_cell(day, today, status, scheduled):
    prefix = ""
    if not scheduled:
        prefix = "."
    elif status == "done":
        prefix = "#"
    elif status == "skipped":
        prefix = "-"

    cell = f"{prefix}{day.day:02d}"
    if day == today:
        cell = f"[{cell}]"
    return cell


def render_calendar(habit_id, today):
    """Render 30 days ending at today as rows of 7 cells.

    Days before created_at are not drawn: the window starts at
    max(created_at, today - 29 days).
    """
    habit = get_habit(habit_id)
    if habit is None:
        return ""

    end = _parse_date(today)
    start = end - timedelta(days=29)
    created = _parse_date(habit["created_at"])
    start = max(start, created)
    if start > end:
        return ""

    status_by_date = {
        log["date"]: log["status"]
        for log in get_logs_30(habit_id, today)
    }

    cells = []
    day = start
    while day <= end:
        status = status_by_date.get(day.isoformat(), "not_marked")
        cells.append(
            _format_cell(day, end, status, _is_scheduled(habit, day))
        )
        day += timedelta(days=1)

    rows = [" ".join(cells[start:start + 7]) for start in range(0, len(cells), 7)]
    return "\n".join(rows) + "\n"


def handle_day_tap(habit_id, date, current_status):
    """Return the next status, or "blocked" outside the habit schedule."""
    habit = get_habit(habit_id)
    if habit is None:
        return "blocked"

    day = _parse_date(date)
    if not _is_scheduled(habit, day):
        return "blocked"

    cycle = {
        "not_marked": "done",
        "done": "skipped",
        "skipped": "not_marked",
    }
    return cycle.get(current_status, "not_marked")


def handle_skip_reason(status_after_tap):
    """Return the skip-reason choices only when the new status is skipped."""
    if status_after_tap == "skipped":
        return list(SKIP_REASONS)
    return []


if __name__ == "__main__":
    water = create_habit(
        title="Вода",
        frequency="daily",
        days_mask=127,
        created_at="2026-11-03",
    )
    screen = render_calendar(water["id"], "2026-12-03")
    print("P1", screen)
    if screen.count("\n") != 5 or "[03]" not in screen or "." in screen:
        raise AssertionError("P1 calendar mismatch")

    mark_day(water["id"], "2026-12-03", "done")
    print("P2", handle_day_tap(water["id"], "2026-12-03", "done"))
    print("P2B", handle_day_tap(water["id"], "2026-12-03", "skipped"))
    logs = get_logs_30(water["id"], "2026-12-03")
    stored_status = next(
        (log["status"] for log in logs if log["date"] == "2026-12-03"),
        None,
    )
    if stored_status != "done":
        raise AssertionError("P2 wrote to store")

    weekdays = create_habit(
        title="По будням",
        frequency="weekdays",
        days_mask=0,
        created_at="2026-11-03",
    )
    print("P3", handle_day_tap(weekdays["id"], "2026-12-05", "not_marked"))
    weekday_screen = render_calendar(weekdays["id"], "2026-12-05")
    if "." not in weekday_screen:
        raise AssertionError("P3 has no shaded cells")

    reading = create_habit(
        title="Чтение",
        frequency="custom_days",
        days_mask=21,  # Monday (0) + Wednesday (2) + Friday (4)
        created_at="2026-11-03",
    )
    # 2026-12-01 is actually Tuesday and 2026-12-05 is Saturday, so the
    # scheduled Monday used by P4 is 2026-11-30, and Tuesday 2026-12-01
    # is the unscheduled day used by P4B.
    mark_day(reading["id"], "2026-11-30", "done")
    print("P4", handle_day_tap(reading["id"], "2026-11-30", "done"))
    print("P4B", handle_day_tap(reading["id"], "2026-12-01", "not_marked"))

    print("P5", handle_skip_reason("skipped"))
    print("P5B", handle_skip_reason("done"))
