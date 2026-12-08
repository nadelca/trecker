"""Console imitation of the habit tracker main screen (step 3).

No real UI, no device integration: every screen is just a string printed to
the terminal.
"""

from habit_store import create_habit, get_habit, delete_habit, mark_day
from habit_metrics import current_streak, completion_30


def _display_title(title):
    """Keep one line, max 40 characters, append "..." when truncated."""
    title = title.replace("\r", " ").replace("\n", " ")
    if len(title) > 40:
        return title[:40] + "..."
    return title


def render_list(habits, today):
    """Return the main screen as a string.

    Habits are ordered by created_at descending (newest on top). Each habit
    gets one line: title, placeholder icon number (0..11), 30-day completion
    percentage and the current streak.
    """
    if not habits:
        return "Добавьте первую привычку\n[+]"

    ordered = sorted(habits, key=lambda habit: habit["created_at"], reverse=True)
    lines = []
    for index, habit in enumerate(ordered):
        title = _display_title(habit["title"])
        icon = index % 12
        percent = completion_30(habit["id"], today)
        streak = current_streak(habit["id"], today)
        lines.append(
            f"{title} | иконка: {icon} | {percent}% | {streak} дней подряд"
        )
    return "\n".join(lines)


def _valid_index(habits, index):
    return (
        isinstance(index, int)
        and not isinstance(index, bool)
        and 0 <= index < len(habits)
    )


def handle_long_press(habits, index):
    """Stub for the long-press menu: ("rename", id) or ("delete", id)."""
    if not _valid_index(habits, index):
        return ("none", None)

    # No dialog yet (step 4); alternate stub actions so both paths exist.
    action = "rename" if index % 2 == 0 else "delete"
    return (action, habits[index]["id"])


def handle_tap(habits, index):
    """Return the habit id for the calendar screen, or None when out of range."""
    if not _valid_index(habits, index):
        return None
    return habits[index]["id"]


if __name__ == "__main__":
    print("P1", repr(render_list([], "2026-12-03")))

    water = create_habit(
        title="Вода",
        frequency="daily",
        days_mask=127,
        created_at="2026-11-20",
    )
    reading = create_habit(
        title="Читать 20 минут",
        frequency="daily",
        days_mask=127,
        # The task's P2 uses 2026-12-01 here, but with the created_at cutoff
        # required in step 2 a 7-day streak ending 2026-12-03 would be only
        # 3 days. This earlier date keeps the requested seven-day streak.
        created_at="2026-11-27",
    )
    from datetime import date as Date, timedelta

    day = Date(2026, 11, 27)
    for _ in range(7):
        mark_day(reading["id"], day.isoformat(), "done")
        day += timedelta(days=1)

    habits = [water, reading]
    print("P2", render_list(habits, "2026-12-03"))

    habit = create_habit(
        title="А" * 40,
        frequency="daily",
        days_mask=127,
        created_at="2026-12-03",
    )
    habit["title"] = "А" * 50
    print("P3", render_list([habit], "2026-12-03"))

    print("P4", handle_long_press(habits, 5))
    print("P4T", handle_tap(habits, 0))
