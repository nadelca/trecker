"""Single executable console tracker.

This is only the entry point: it imports the functions from the step modules
and wires them into one command loop. The modules themselves are unchanged.
"""

from datetime import date, datetime, time

from habit_store import (
    create_habit,
    get_habit,
    mark_day,
    get_logs_30,
    update_habit,
)
from habit_metrics import completion_30, current_streak
from habit_screen import render_list
from habit_form import validate_form, submit_form
from habit_calendar import render_calendar, handle_day_tap
from habit_stats import render_stats
from habit_swipe import handle_swipe_right
from habit_notify import reminder_text


class HabitTracker:
    """In-memory session: the same habit dicts that live in habit_store."""

    def __init__(self):
        self.habits = []
        self._notified = set()
        self._pending_reminders = set()

    def _today(self):
        return date.today().isoformat()

    def main_screen(self):
        return render_list(self.habits, self._today())

    def find(self, prefix):
        """Find a habit by the first 4 characters of its UUID (or full id)."""
        prefix = prefix.strip()
        if not prefix:
            return None
        matches = [
            habit for habit in self.habits if habit["id"].startswith(prefix)
        ]
        if len(matches) == 1:
            return matches[0]
        return None

    def _scheduled_on(self, habit, day):
        frequency = habit["frequency"]
        if frequency == "daily":
            return True
        if frequency == "weekdays":
            return day.weekday() < 5
        # custom_days: Monday = bit 0 ... Sunday = bit 6
        return bool(habit["days_mask"] & (1 << day.weekday()))

    def schedule_reminder(self, habit_id, reminder_time, now=None):
        """Return a due local reminder, or None.

        The loop calls this for every habit. A reminder fires at most once per
        day and only when that day is scheduled for the habit.
        """
        if reminder_time is None:
            return None

        habit = get_habit(habit_id)
        if habit is None:
            return None

        if now is None:
            now = datetime.now()

        try:
            due_time = datetime.strptime(reminder_time, "%H:%M").time()
        except (TypeError, ValueError):
            return None

        today = now.date()
        created = date.fromisoformat(habit["created_at"])
        if today < created or not self._scheduled_on(habit, today):
            return None
        if now.time() < due_time:
            return None

        key = (habit_id, today.isoformat())
        if key in self._notified:
            return None

        self._notified.add(key)
        self._pending_reminders.add(habit_id)
        prefix = habit["id"][:4]
        return f"{reminder_text(habit['title'])}  y {prefix} / n"

    def collect_reminders(self, now=None):
        """Check all habits with an enabled reminder; return due messages."""
        if now is None:
            now = datetime.now()

        messages = []
        for habit in list(self.habits):
            reminder_time = habit.get("reminder_time")
            if reminder_time is None:
                continue
            message = self.schedule_reminder(
                habit["id"], reminder_time, now=now
            )
            if message is not None:
                messages.append(message)
        return messages

    def confirm_reminder(self, prefix):
        """Handle "y <id>": mark today done through the swipe module."""
        habit = self.find(prefix)
        if habit is None:
            return "нет такой привычки"

        self._pending_reminders.discard(habit["id"])
        changed = handle_swipe_right(habit["id"], self._today())
        return "ok" if changed == 1 else "уже отмечено"

    def create(self, title, frequency, days_mask=127, reminder_time=None, color=0):
        validation = validate_form(
            title, frequency, days_mask, reminder_time, color
        )
        if not validation["ok"]:
            return "Ошибки: " + ", ".join(validation["errors"])

        result = submit_form(
            title, frequency, days_mask, reminder_time, color
        )
        if result[0] == "invalid":
            return "Ошибки: " + ", ".join(result[1])

        habit = get_habit(result[1])
        self.habits.append(habit)
        return f"Создано: {habit['title']}"

    def create_interactive(self):
        title = input("Название: ")
        frequency = input("Частота [daily/weekdays/custom_days] (daily): ").strip()
        if not frequency:
            frequency = "daily"

        days_mask_text = input("Маска дней 0-127 (127): ").strip()
        days_mask = int(days_mask_text) if days_mask_text else 127

        reminder_time = input("Напоминание HH:MM (пусто — выключено): ").strip()
        if not reminder_time:
            reminder_time = None

        color_text = input("Цвет 0-5 (0): ").strip()
        color = int(color_text) if color_text else 0

        result = self.create(title, frequency, days_mask, reminder_time, color)
        if result.startswith("Создано: "):
            habit = self.habits[-1]
            result = f"{result} id: {habit['id'][:4]}"
        return result

    def calendar(self, prefix):
        habit = self.find(prefix)
        if habit is None:
            return "нет такой привычки"
        return render_calendar(habit["id"], self._today())

    def stats(self, prefix):
        habit = self.find(prefix)
        if habit is None:
            return "нет такой привычки"
        return render_stats(habit["id"], self._today())

    def tap(self, prefix, date_text):
        """Handle one day tap and write the returned status to the store."""
        habit = self.find(prefix)
        if habit is None:
            return "нет такой привычки"

        date_text = date_text.strip()
        if date_text.lower() in ("сегодня", "today"):
            date_text = self._today()

        try:
            day = date.fromisoformat(date_text)
        except ValueError:
            return "нет такой даты"
        if day.isoformat() != date_text:
            return "нет такой даты"

        created = date.fromisoformat(habit["created_at"])
        if day < created:
            return "нет такой даты"

        current_status = "not_marked"
        for log in get_logs_30(habit["id"], date_text):
            if log["date"] == date_text:
                current_status = log["status"]
                break

        new_status = handle_day_tap(habit["id"], date_text, current_status)
        if new_status == "blocked":
            return "blocked"

        mark_day(habit["id"], date_text, new_status)
        return "ok"

    def execute(self, line):
        """Execute one console command. Returns text for printing."""
        parts = line.strip().split()
        if not parts:
            return None

        command = parts[0].lower()
        if command == "q":
            return "выход"

        if command == "n":
            if self._pending_reminders:
                self._pending_reminders.clear()
                return "закрыто"
            return self.create_interactive()

        if command == "y":
            if len(parts) != 2:
                return "использование: y <id>"
            return self.confirm_reminder(parts[1])

        if command == "l":
            if len(parts) != 2:
                return "использование: l <id>"
            return self.calendar(parts[1])

        if command == "t":
            if len(parts) != 3:
                return "использование: t <id> <date>"
            return self.tap(parts[1], parts[2])

        if command == "s":
            if len(parts) != 2:
                return "использование: s <id>"
            return self.stats(parts[1])

        return f"неизвестная команда: {command}"


# Module-level convenience wrapper for callers that only need the reminder
# check, with its own once-per-day notification state.
_reminder_helper = HabitTracker()


def schedule_reminder(habit_id, reminder_time, now=None):
    return _reminder_helper.schedule_reminder(habit_id, reminder_time, now=now)


def interactive():
    """Interactive one-command-at-a-time loop (not used by the demo block)."""
    tracker = HabitTracker()
    print(tracker.main_screen())

    while True:
        for reminder in tracker.collect_reminders():
            print(reminder)

        try:
            line = input("> ").strip()
        except EOFError:
            print("выход")
            break
        if not line:
            continue
        if line.split()[0].lower() == "q":
            print("выход")
            break

        result = tracker.execute(line)
        if result is not None:
            print(result)
        if line.split()[0].lower() == "n" and result is not None and result.startswith("Создано: "):
            print(tracker.main_screen())


if __name__ == "__main__":
    tracker = HabitTracker()

    print("P1", tracker.main_screen().replace("\n", " | "))

    message = tracker.create("Вода", "daily")
    habit = tracker.habits[0]
    prefix = habit["id"][:4]
    print("P2", message, "id:", prefix)

    today = date.today().isoformat()
    print("P3", tracker.execute(f"t {prefix} Сегодня"))
    status = next(
        (
            log["status"]
            for log in get_logs_30(habit["id"], today)
            if log["date"] == today
        ),
        None,
    )
    if status != "done":
        raise AssertionError("P3 not marked")

    stats_screen = tracker.execute(f"s {prefix}")
    print("P4", stats_screen.replace("\n", " | "))
    if "100" not in stats_screen or "1 из 1 дней выполнено" not in stats_screen:
        raise AssertionError("P4 stats")
    if completion_30(habit["id"], today) != 100:
        raise AssertionError("P4 completion_30")
    if current_streak(habit["id"], today) != 1:
        raise AssertionError("P4 current_streak")

    print("P5", tracker.execute(f"t {prefix} 2026-11-20"))
    if get_logs_30(habit["id"], "2026-11-20"):
        raise AssertionError("P5 wrote before created_at")

    print("P6", tracker.execute("q"))

    # P7: the same "Вода" habit is daily with a 09:00 reminder at today 09:00.
    update_habit(habit["id"], reminder_time="09:00")
    habit["reminder_time"] = "09:00"
    p7_now = datetime.combine(date.today(), time(9, 0))
    p7_messages = tracker.collect_reminders(p7_now)
    print("P7", " | ".join(p7_messages))
    if not any("Вода — отметить?" in message for message in p7_messages):
        raise AssertionError("P7 reminder missing")

    # P8: the same habit is weekdays; Saturday 2026-12-05 at 09:00.
    update_habit(habit["id"], frequency="weekdays")
    habit["frequency"] = "weekdays"
    p8_now = datetime.combine(date(2026, 12, 5), time(9, 0))
    p8_messages = tracker.collect_reminders(p8_now)
    print("P8 2026-12-05 09:00")
    for message in p8_messages:
        print(message)
    if p8_messages:
        raise AssertionError("P8 reminded on Saturday")

    # P9: the same habit has reminder_time=None at 09:00, 12:00 and 18:00.
    update_habit(habit["id"], reminder_time=None)
    habit["reminder_time"] = None
    p9_all_messages = []
    for hour in (9, 12, 18):
        p9_now = datetime.combine(date.today(), time(hour, 0))
        p9_messages = tracker.collect_reminders(p9_now)
        print(f"P9 {hour:02d}:00")
        for message in p9_messages:
            print(message)
        p9_all_messages.extend(p9_messages)
    if p9_all_messages:
        raise AssertionError("P9 reminded with None")
