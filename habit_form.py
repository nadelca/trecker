"""Console imitation of the habit create/edit form (step 4).

No real UI: validation is a pure function, submission/edit work with the
in-memory store from habit_store.py and return tuples.
"""

from habit_store import create_habit, get_habit, update_habit


def validate_form(title, frequency, days_mask, reminder_time, color):
    """Validate form fields without touching the store.

    Returns {"ok": bool, "errors": list[str]}.
    """
    stripped_title = title.strip() if isinstance(title, str) else ""
    errors = []

    if not stripped_title:
        errors.append("title_empty")
    if len(stripped_title) > 40:
        errors.append("title_too_long")

    if frequency == "custom_days":
        mask = days_mask if isinstance(days_mask, int) else 0
        if (mask & 0x7F) == 0:
            errors.append("no_days")

    return {"ok": not errors, "errors": errors}


def submit_form(title, frequency, days_mask, reminder_time, color):
    """Create a habit when the form is valid, otherwise return errors."""
    validation = validate_form(
        title, frequency, days_mask, reminder_time, color
    )
    if not validation["ok"]:
        return ("invalid", validation["errors"])

    habit = create_habit(
        title=title.strip(),
        frequency=frequency,
        days_mask=days_mask,
        reminder_time=reminder_time,
        color=color,
    )
    return ("created", habit["id"])


def edit_form(habit_id, title, frequency, days_mask, reminder_time, color):
    """Update an existing habit when the form is valid."""
    if get_habit(habit_id) is None:
        return ("not_found", None)

    validation = validate_form(
        title, frequency, days_mask, reminder_time, color
    )
    if not validation["ok"]:
        return ("invalid", validation["errors"])

    try:
        update_habit(
            habit_id,
            title=title.strip(),
            frequency=frequency,
            days_mask=days_mask,
            reminder_time=reminder_time,
            color=color,
        )
    except KeyError:
        return ("not_found", None)
    return ("updated", habit_id)


if __name__ == "__main__":
    print("P1", validate_form("", "daily", 127, None, 0)["ok"])

    print(
        "P2",
        validate_form("Читать", "custom_days", 0, None, 0)["errors"],
    )

    result = submit_form("Вода", "daily", 127, "09:00", 0)
    print("P3", result)
    p3_id = result[1]
    stored = get_habit(p3_id)
    if (
        stored is None
        or stored["reminder_time"] != "09:00"
        or stored["frequency"] != "daily"
    ):
        raise AssertionError("P3 storage mismatch")

    result = submit_form("А" * 50, "daily", 127, None, 0)
    print("P4", result)
    for habit_id in [p3_id]:
        leaked = get_habit(habit_id)
        if leaked is not None and leaked["title"] == "А" * 50:
            raise AssertionError("P4 leaked into store")

    result = edit_form(p3_id, "Вода 2л", "daily", 127, "09:00", 3)
    print("P5", result)
    edited = get_habit(p3_id)
    if (
        edited is None
        or edited["title"] != "Вода 2л"
        or edited["color"] != 3
        or edited["frequency"] != "daily"
    ):
        raise AssertionError("P5 storage mismatch")

    print(
        "P5B",
        edit_form("no-such-id", "Неизвестно", "daily", 127, None, 0),
    )
