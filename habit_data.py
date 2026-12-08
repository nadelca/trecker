"""Per-user persistence and simple name+PIN auth for the web carrier.

This module does not touch the core habit modules. The web server swaps
habit_store._default_store per request to isolate users.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
from pathlib import Path

from habit_store import HabitStore

DATA_DIR = Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parent / "data"))
USERS_FILE = DATA_DIR / "users.json"
SECRET_FILE = DATA_DIR / "secret.txt"

_lock = threading.RLock()


def _ensure_dir():
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def _read_json(path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _write_json(path, data):
    _ensure_dir()
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _secret():
    _ensure_dir()
    if SECRET_FILE.exists():
        value = SECRET_FILE.read_text(encoding="utf-8").strip()
        if value:
            return value.encode("utf-8")
    value = secrets.token_hex(32)
    SECRET_FILE.write_text(value, encoding="utf-8")
    return value.encode("utf-8")


def _load_users():
    data = _read_json(USERS_FILE, {"users": []})
    if not isinstance(data, dict) or not isinstance(data.get("users"), list):
        return {"users": []}
    return data


def _save_users(data):
    _write_json(USERS_FILE, data)


def _norm_name(name):
    return " ".join(str(name).strip().split())


def _name_key(name):
    return _norm_name(name).casefold()


def _hash_pin(pin, salt):
    return hashlib.pbkdf2_hmac(
        "sha256",
        str(pin).encode("utf-8"),
        bytes.fromhex(salt),
        120_000,
    ).hex()


def _new_salt():
    return secrets.token_hex(16)


def create_or_verify_user(name, pin):
    """Return (ok, user_or_error). Creates account if name is new."""
    name = _norm_name(name)
    pin = str(pin)
    if len(name) < 2:
        return False, "Имя должно быть не короче 2 символов"
    if len(name) > 40:
        return False, "Имя слишком длинное"
    if len(pin) < 4:
        return False, "PIN должен быть не короче 4 символов"
    if len(pin) > 32:
        return False, "PIN слишком длинный"

    with _lock:
        data = _load_users()
        for user in data["users"]:
            if _name_key(user.get("name", "")) == _name_key(name):
                salt = user.get("salt", "")
                expected = user.get("pin_hash", "")
                actual = _hash_pin(pin, salt)
                if not hmac.compare_digest(actual, expected):
                    return False, "Неверный PIN"
                return True, {"id": user["id"], "name": user["name"]}

        user = {
            "id": secrets.token_hex(8),
            "name": name,
            "salt": _new_salt(),
        }
        user["pin_hash"] = _hash_pin(pin, user["salt"])
        data["users"].append(user)
        _save_users(data)
        save_store(user["id"], HabitStore())
        return True, {"id": user["id"], "name": user["name"]}


def get_user_by_id(user_id):
    with _lock:
        data = _load_users()
        for user in data["users"]:
            if user.get("id") == user_id:
                return {"id": user["id"], "name": user["name"]}
    return None


def make_session(user_id):
    payload = str(user_id)
    sig = hmac.new(_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    raw = f"{payload}.{sig}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def read_session(token):
    if not token:
        return None
    try:
        raw = base64.urlsafe_b64decode(token.encode("ascii")).decode("utf-8")
        user_id, sig = raw.rsplit(".", 1)
    except Exception:
        return None
    expected = hmac.new(_secret(), user_id.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    return get_user_by_id(user_id)


def _store_path(user_id):
    safe = "".join(ch for ch in str(user_id) if ch.isalnum() or ch in "-_")
    return DATA_DIR / f"habits_{safe}.json"


def load_store(user_id):
    with _lock:
        data = _read_json(_store_path(user_id), None)
    store = HabitStore()
    if not isinstance(data, dict):
        return store

    habits = data.get("habits")
    logs = data.get("logs")
    if isinstance(habits, dict):
        for habit_id, habit in habits.items():
            if isinstance(habit, dict) and "id" in habit:
                store._habits[habit_id] = dict(habit)
    if isinstance(logs, list):
        for item in logs:
            if not isinstance(item, dict):
                continue
            habit_id = item.get("habit_id")
            date = item.get("date")
            status = item.get("status")
            if not habit_id or not date or not status:
                continue
            store._logs[(habit_id, date)] = {
                "habit_id": habit_id,
                "date": date,
                "status": status,
                "reason": item.get("reason"),
            }
    return store


def save_store(user_id, store):
    data = {
        "habits": store._habits,
        "logs": list(store._logs.values()),
    }
    with _lock:
        _write_json(_store_path(user_id), data)
