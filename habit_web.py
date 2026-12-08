"""Web carrier for the habit tracker.

The core modules are used as-is. This file only serves the HTML shell and
translates query actions into calls to the core functions.

Per-user data is isolated by name+PIN login and persisted on disk.
"""

from __future__ import annotations

import html
import json
import os
import threading
from datetime import date, datetime, timedelta
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import habit_data
import habit_store
from habit_calendar import handle_day_tap, handle_skip_reason, render_calendar
from habit_form import submit_form, validate_form
from habit_metrics import completion_30, current_streak
from habit_notify import reminder_text
from habit_screen import _display_title
from habit_stats import render_stats
from habit_store import VALID_REASONS, get_logs_30, mark_day, update_habit
from habit_swipe import handle_swipe_right

HERE = Path(__file__).resolve().parent
HTML_FILE = HERE / "habit_web.html"
PORT = int(os.environ.get("PORT", "8000"))

_notified = set()
_notified_lock = threading.Lock()
_user_locks: dict[str, threading.RLock] = {}
_user_locks_lock = threading.Lock()


def _user_lock(user_id):
    with _user_locks_lock:
        lock = _user_locks.get(user_id)
        if lock is None:
            lock = threading.RLock()
            _user_locks[user_id] = lock
        return lock


def all_habits():
    """Return the actual dicts from the shared in-memory store."""
    return list(habit_store._default_store._habits.values())


def find_habit(prefix):
    if not prefix:
        return None
    matches = [habit for habit in all_habits() if habit["id"].startswith(prefix)]
    return matches[0] if len(matches) == 1 else None


def today_iso():
    return date.today().isoformat()


def parse_date(value):
    if value in (None, "", "сегодня", "today"):
        return today_iso()
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed.isoformat()


def parse_now(value):
    if not value:
        return datetime.now()
    value = value.replace(" ", "T")
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return datetime.now()


def current_status(habit_id, date_str):
    for log in get_logs_30(habit_id, date_str):
        if log["date"] == date_str:
            return log["status"]
    return "not_marked"


def is_scheduled(habit, day):
    frequency = habit["frequency"]
    if frequency == "daily":
        return True
    if frequency == "weekdays":
        return day.weekday() < 5
    return bool(habit["days_mask"] & (1 << day.weekday()))


def due_reminder(habit, now=None):
    """Same scheduling rules as the console carrier, using core reminder text."""
    if habit.get("reminder_time") is None:
        return None
    if now is None:
        now = datetime.now()
    try:
        due = datetime.strptime(habit["reminder_time"], "%H:%M").time()
    except (TypeError, ValueError):
        return None
    day = now.date()
    try:
        created = date.fromisoformat(habit["created_at"])
    except ValueError:
        return None
    if day < created or not is_scheduled(habit, day):
        return None
    if now.time() < due:
        return None
    key = (habit["id"], day.isoformat())
    with _notified_lock:
        if key in _notified:
            return None
        _notified.add(key)
    return reminder_text(habit["title"])


def first(params, name, default=""):
    values = params.get(name)
    return values[0] if values else default


def render_list_html():
    indexed = list(enumerate(all_habits()))
    ordered = [
        habit
        for _, habit in sorted(
            indexed,
            key=lambda pair: (pair[1]["created_at"], pair[0]),
            reverse=True,
        )
    ]
    if not ordered:
        return (
            '<div class="empty">'
            "<p>Добавьте первую привычку</p>"
            '<button class="fab" data-action="new" title="Добавить">+</button>'
            "</div>"
        )

    today = today_iso()
    rows = []
    for habit in ordered:
        prefix = habit["id"][:4]
        title = html.escape(_display_title(habit["title"]))
        percent = completion_30(habit["id"], today)
        streak = current_streak(habit["id"], today)
        rows.append(
            f'<div class="habit" data-id="{prefix}">'
            f'<button class="habit-main" data-action="calendar" data-id="{prefix}">'
            f'<span class="habit-title">{title}</span>'
            f'<span class="habit-meta">{percent}% · {streak} дней подряд</span>'
            "</button>"
            f'<button class="habit-done" data-action="swipe" data-id="{prefix}">'
            "Отметить сегодня"
            "</button>"
            "</div>"
        )
    return (
        '<div class="list">'
        + "".join(rows)
        + "</div>"
        + '<button class="fab" data-action="new" title="Добавить">+</button>'
    )


def render_calendar_html(prefix):
    habit = find_habit(prefix)
    if habit is None:
        return '<div class="errors">нет такой привычки</div>'

    today = today_iso()
    end = date.fromisoformat(today)
    start = max(
        end - timedelta(days=29),
        date.fromisoformat(habit["created_at"]),
    )
    days = []
    day = start
    while day <= end:
        days.append(day)
        day += timedelta(days=1)

    cells = []
    index = 0
    for line in render_calendar(habit["id"], today).strip().splitlines():
        for token in line.split():
            if index >= len(days):
                break
            current = days[index]
            index += 1
            raw = token.strip("[]")
            marker = raw[:1]
            if marker == ".":
                status = "blocked"
            elif marker == "#":
                status = "done"
            elif marker == "-":
                status = "skipped"
            else:
                status = "not_marked"

            classes = ["day", status]
            if current == end:
                classes.append("today")
            label = f"{current.day:02d}"
            if status == "blocked":
                cells.append(
                    f'<button class="{" ".join(classes)}" disabled>{label}</button>'
                )
            else:
                cells.append(
                    f'<button class="{" ".join(classes)}" data-action="day" '
                    f'data-id="{habit["id"][:4]}" data-date="{current.isoformat()}" '
                    f'data-status="{status}">{label}</button>'
                )

    reasons = handle_skip_reason("skipped")
    reason_labels = {
        "forgot": "Забыл",
        "no_time": "Не было времени",
        "unwell": "Плохо себя чувствовал",
        "other": "Другое",
    }
    reason_buttons = "".join(
        f'<button data-action="reason" data-id="{habit["id"][:4]}" '
        f'data-reason="{reason}">{reason_labels.get(reason, reason)}</button>'
        for reason in reasons
    )
    return (
        '<div class="calendar-screen">'
        '<div class="toolbar">'
        '<button data-action="back">← Назад</button>'
        f'<strong>{html.escape(_display_title(habit["title"]))}</strong>'
        f'<button data-action="stats" data-id="{habit["id"][:4]}">Статистика</button>'
        "</div>"
        f'<div class="grid">{"".join(cells)}</div>'
        '<div class="reason-panel hidden" id="reason-panel">'
        "<p>Причина пропуска (необязательно):</p>"
        f'<div class="reason-buttons">{reason_buttons}'
        '<button data-action="reason-close">не указывать</button>'
        "</div></div></div>"
    )


def render_stats_html(prefix):
    habit = find_habit(prefix)
    if habit is None:
        return '<div class="errors">нет такой привычки</div>'
    stats = render_stats(habit["id"], today_iso())
    return (
        '<div class="stats-screen">'
        '<div class="toolbar">'
        f'<button data-action="calendar" data-id="{habit["id"][:4]}">← Назад</button>'
        "<strong>Статистика</strong>"
        "</div>"
        f'<pre class="stats">{html.escape(stats)}</pre>'
        "</div>"
    )


def handle_create(params):
    title = first(params, "title").strip()
    frequency = first(params, "frequency", "daily").strip() or "daily"
    reminder_time = first(params, "reminder_time").strip() or None
    color_text = first(params, "color", "0").strip() or "0"
    try:
        color = int(color_text)
    except ValueError:
        color = 0

    days_text = first(params, "days").strip()
    if frequency == "daily":
        days_mask = 127
    elif frequency == "weekdays":
        days_mask = 31
    else:
        try:
            days_mask = int(days_text) if days_text else 0
        except ValueError:
            days_mask = 0

    validation = validate_form(
        title, frequency, days_mask, reminder_time, color
    )
    if not validation["ok"]:
        return (
            '<div class="errors">Ошибки: '
            + ", ".join(validation["errors"])
            + "</div>"
        )

    result = submit_form(title, frequency, days_mask, reminder_time, color)
    if result[0] == "invalid":
        return (
            '<div class="errors">Ошибки: '
            + ", ".join(result[1])
            + "</div>"
        )

    habit = find_habit(result[1])
    if habit is None:
        return '<div class="errors">нет такой привычки</div>'
    return (
        f'<div class="created">Создано: {html.escape(habit["title"])} '
        f'id: {habit["id"][:4]}</div>'
    )


def handle_tap(params):
    habit = find_habit(first(params, "id"))
    if habit is None:
        return "нет такой привычки"

    date_str = parse_date(first(params, "date"))
    if date_str is None:
        return "нет такой даты"

    created = date.fromisoformat(habit["created_at"])
    if date.fromisoformat(date_str) < created:
        return "нет такой даты"

    status = current_status(habit["id"], date_str)
    new_status = handle_day_tap(habit["id"], date_str, status)
    if new_status == "blocked":
        return "blocked"

    mark_day(habit["id"], date_str, new_status)
    return "ok"


def handle_reason(params):
    habit = find_habit(first(params, "id"))
    if habit is None:
        return "нет такой привычки"

    date_str = parse_date(first(params, "date"))
    if date_str is None:
        return "нет такой даты"

    reason = first(params, "reason")
    if reason not in VALID_REASONS:
        return "bad reason"

    mark_day(habit["id"], date_str, "skipped", reason=reason)
    return "ok"


def handle_swipe(params):
    habit = find_habit(first(params, "id"))
    if habit is None:
        return "нет такой привычки"
    changed = handle_swipe_right(habit["id"], today_iso())
    return "ok" if changed == 1 else "уже отмечено"


def handle_update(params):
    """Change habit fields through the core store (used by tests)."""
    habit = find_habit(first(params, "id"))
    if habit is None:
        return "нет такой привычки"

    changes = {}
    if "title" in params:
        changes["title"] = first(params, "title")
    if "frequency" in params:
        changes["frequency"] = first(params, "frequency")
    if "days" in params:
        try:
            changes["days_mask"] = int(first(params, "days"))
        except ValueError:
            return "bad days"
    if "reminder_time" in params:
        changes["reminder_time"] = first(params, "reminder_time") or None
    if "color" in params:
        try:
            changes["color"] = int(first(params, "color"))
        except ValueError:
            return "bad color"

    if not changes:
        return "no changes"
    try:
        update_habit(habit["id"], **changes)
    except (KeyError, ValueError) as error:
        return f"ошибка: {error}"
    return "ok"


def handle_reminder(params):
    now = parse_now(first(params, "now"))
    prefix = first(params, "id")
    if prefix:
        habit = find_habit(prefix)
        habits = [habit] if habit is not None else []
    else:
        habits = all_habits()

    lines = []
    for habit in habits:
        message = due_reminder(habit, now)
        if message is not None:
            lines.append(
                f'<div class="reminder" data-id="{habit["id"][:4]}">'
                f"{html.escape(message)}</div>"
            )
    if not lines:
        return '<div class="reminders"></div>'
    return "\n".join(lines)


class HabitHandler(BaseHTTPRequestHandler):
    def _send(self, body, content_type, status=200, headers=None):
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(payload)

    def _read_body_params(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length > 0 else b""
        content_type = self.headers.get("Content-Type", "")
        if "application/x-www-form-urlencoded" in content_type:
            return parse_qs(raw.decode("utf-8", errors="replace"))
        if "application/json" in content_type:
            try:
                data = json.loads(raw.decode("utf-8") or "{}")
            except Exception:
                return {}
            if isinstance(data, dict):
                return {k: [v] if not isinstance(v, list) else v for k, v in data.items()}
        return parse_qs(raw.decode("utf-8", errors="replace"))

    def _cookies(self):
        cookie = SimpleCookie()
        cookie.load(self.headers.get("Cookie", ""))
        return cookie

    def _session_user(self):
        cookie = self._cookies()
        morsel = cookie.get("habit_session")
        token = morsel.value if morsel else ""
        return habit_data.read_session(token)

    def _html_file(self):
        if HTML_FILE.exists():
            return HTML_FILE.read_text(encoding="utf-8")
        return "<h1>habit_web.html не найден</h1>"

    def _require_user(self):
        user = self._session_user()
        if user is None:
            self._send("auth required", "text/plain; charset=utf-8", status=401)
            return None
        return user

    def _run_as_user(self, user, fn, *, save=False):
        lock = _user_lock(user["id"])
        with lock:
            habit_store._default_store = habit_data.load_store(user["id"])
            result = fn()
            if save:
                habit_data.save_store(user["id"], habit_store._default_store)
            return result

    def _handle_login(self, params):
        name = first(params, "name").strip()
        pin = first(params, "pin")
        ok, user_or_error = habit_data.create_or_verify_user(name, pin)
        if not ok:
            self._send(user_or_error, "text/plain; charset=utf-8", status=400)
            return
        session = habit_data.make_session(user_or_error["id"])
        cookie = (
            f"habit_session={session}; Path=/; HttpOnly; SameSite=Lax; Max-Age=31536000"
        )
        body = f"ok:{html.escape(user_or_error['name'])}"
        self._send(body, "text/plain; charset=utf-8", headers={"Set-Cookie": cookie})

    def _handle_logout(self):
        cookie = "habit_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
        self._send("ok", "text/plain; charset=utf-8", headers={"Set-Cookie": cookie})

    def _handle_me(self):
        user = self._session_user()
        if user is None:
            self._send("anonymous", "text/plain; charset=utf-8", status=401)
            return
        self._send(f"ok:{user['name']}", "text/plain; charset=utf-8")

    def do_POST(self):
        parsed = urlparse(self.path)
        params = self._read_body_params()
        if parsed.path == "/login":
            self._handle_login(params)
            return
        if parsed.path == "/logout":
            self._handle_logout()
            return
        self._send("not found", "text/plain; charset=utf-8", status=404)

    def do_GET(self):
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)

        if parsed.path == "/login":
            # Convenience for manual/curl checks; UI uses POST.
            self._handle_login(params)
            return
        if parsed.path == "/logout":
            self._handle_logout()
            return
        if parsed.path == "/me":
            self._handle_me()
            return

        if parsed.path in ("/", "/habit_web.html") and not parsed.query:
            self._send(self._html_file(), "text/html; charset=utf-8")
            return

        action = first(params, "action")
        if not action:
            self._send(self._html_file(), "text/html; charset=utf-8")
            return

        user = self._require_user()
        if user is None:
            return

        if action == "list":
            body = self._run_as_user(user, render_list_html)
            self._send(body, "text/html; charset=utf-8")
        elif action == "create":
            body = self._run_as_user(user, lambda: handle_create(params), save=True)
            self._send(body, "text/html; charset=utf-8")
        elif action == "calendar":
            body = self._run_as_user(
                user, lambda: render_calendar_html(first(params, "id"))
            )
            self._send(body, "text/html; charset=utf-8")
        elif action == "tap":
            body = self._run_as_user(user, lambda: handle_tap(params), save=True)
            self._send(body, "text/plain; charset=utf-8")
        elif action == "stats":
            body = self._run_as_user(
                user, lambda: render_stats_html(first(params, "id"))
            )
            self._send(body, "text/html; charset=utf-8")
        elif action == "reason":
            body = self._run_as_user(user, lambda: handle_reason(params), save=True)
            self._send(body, "text/plain; charset=utf-8")
        elif action == "swipe":
            body = self._run_as_user(user, lambda: handle_swipe(params), save=True)
            self._send(body, "text/plain; charset=utf-8")
        elif action == "update":
            body = self._run_as_user(user, lambda: handle_update(params), save=True)
            self._send(body, "text/plain; charset=utf-8")
        elif action == "reminder":
            body = self._run_as_user(user, lambda: handle_reminder(params), save=True)
            self._send(body, "text/html; charset=utf-8")
        else:
            self._send("неизвестное действие", "text/plain; charset=utf-8")

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args))


def main():
    server = ThreadingHTTPServer(("0.0.0.0", PORT), HabitHandler)
    print(f"habit_web: http://127.0.0.1:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
