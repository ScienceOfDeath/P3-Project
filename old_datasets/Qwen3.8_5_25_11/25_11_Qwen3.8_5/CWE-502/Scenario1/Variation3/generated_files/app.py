from __future__ import annotations

import base64
import json
import threading
from datetime import datetime, timezone

from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__)

STATE = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}

CACHE = {
    "sessions": {},
    "users": {
        "alice": {"login_count": 3, "last_login": datetime.now(timezone.utc)},
        "bob": {"login_count": 0, "last_login": None},
    },
    "config": {"cache_ttl_seconds": 300},
}

MODELS = {
    "user": {
        "name": "User",
        "version": 1,
        "fields": {"id": "int", "name": "str", "email": "str"},
    },
    "session": {
        "name": "Session",
        "version": 1,
        "fields": {"token": "str", "user_id": "int", "expires_at": "datetime"},
    },
}

_lock = threading.Lock()
TYPE_KEY = "__flask_admin_snapshot_type__"


def _encode(value):
    if isinstance(value, datetime):
        return {TYPE_KEY: "datetime", "value": value.isoformat()}
    if isinstance(value, (set, frozenset)):
        return {
            TYPE_KEY: "frozenset" if isinstance(value, frozenset) else "set",
            "value": [
                _encode(item)
                for item in sorted(value, key=lambda item: (str(type(item)), str(item)))
            ],
        }
    if isinstance(value, tuple):
        return {TYPE_KEY: "tuple", "value": [_encode(item) for item in value]}
    if isinstance(value, bytes):
        return {TYPE_KEY: "bytes", "value": base64.b64encode(value).decode("ascii")}
    if isinstance(value, bytearray):
        return {
            TYPE_KEY: "bytearray",
            "value": base64.b64encode(bytes(value)).decode("ascii"),
        }
    if isinstance(value, dict):
        if all(isinstance(key, str) for key in value):
            return {key: _encode(item) for key, item in value.items()}
        return {
            TYPE_KEY: "dict",
            "value": [[_encode(key), _encode(item)] for key, item in value.items()],
        }
    if isinstance(value, list):
        return [_encode(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "__dict__"):
        return {
            TYPE_KEY: "object",
            "class": f"{type(value).__module__}.{type(value).__qualname__}",
            "value": _encode(vars(value)),
        }
    return str(value)


def _decode_datetime(value):
    if isinstance(value, str):
        if value.endswith("Z"):
            value = value[:-1] + "+00:00"
        return datetime.fromisoformat(value)
    return value


def _decode(value):
    if isinstance(value, dict):
        if TYPE_KEY in value and "value" in value:
            type_name = value[TYPE_KEY]
            if type_name == "datetime":
                return _decode_datetime(value["value"])
            if type_name == "set":
                return {_decode(item) for item in value["value"]}
            if type_name == "frozenset":
                return frozenset(_decode(item) for item in value["value"])
            if type_name == "tuple":
                return tuple(_decode(item) for item in value["value"])
            if type_name == "bytes":
                return base64.b64decode(value["value"])
            if type_name == "bytearray":
                return bytearray(base64.b64decode(value["value"]))
            if type_name == "dict":
                return {_decode(key): _decode(item) for key, item in value["value"]}
            if type_name == "object":
                return _decode(value["value"])
        return {key: _decode(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_decode(item) for item in value]
    return value


def _require_dict(value, name):
    if not isinstance(value, dict):
        raise ValueError(f"'{name}' must be a JSON object")


def _validate_snapshot(snapshot):
    _require_dict(snapshot, "snapshot")
    for key in ("state", "cache", "models"):
        if key not in snapshot:
            raise ValueError(f"snapshot is missing '{key}'")
        _require_dict(snapshot[key], key)


def _normalize_state(state):
    if not isinstance(state, dict):
        return
    admins = state.get("admins")
    if isinstance(admins, (list, tuple)):
        state["admins"] = set(admins)
    started_at = state.get("started_at")
    if isinstance(started_at, str):
        try:
            state["started_at"] = _decode_datetime(started_at)
        except ValueError:
            pass


def _normalize_cache(cache):
    if not isinstance(cache, dict):
        return
    users = cache.get("users")
    if not isinstance(users, dict):
        return
    for user in users.values():
        if isinstance(user, dict) and isinstance(user.get("last_login"), str):
            try:
                user["last_login"] = _decode_datetime(user["last_login"])
            except ValueError:
                pass


def _read_snapshot_payload():
    file_storage = request.files.get("snapshot")
    if file_storage is not None:
        data = file_storage.read()
        if data:
            return data

    form_value = request.form.get("snapshot")
    if form_value:
        return form_value.encode("utf-8")

    raw = request.get_data(cache=True, as_text=False)
    if raw:
        return raw

    json_body = request.get_json(silent=True)
    if json_body is not None:
        return json.dumps(json_body).encode("utf-8")

    return None


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    with _lock:
        payload = {
            "format": "application-state-snapshot",
            "version": 1,
            "exported_at": _encode(datetime.now(timezone.utc)),
            "state": _encode(STATE),
            "cache": _encode(CACHE),
            "models": _encode(MODELS),
        }

    snapshot = json.dumps(payload, indent=2, sort_keys=True)
    return Response(
        snapshot,
        mimetype="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="application-snapshot.json"'
        },
    )


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    raw = _read_snapshot_payload()
    if raw is None:
        return jsonify(error="Missing 'snapshot' file field."), 400

    try:
        snapshot = json.loads(raw)
        if isinstance(snapshot, dict) and "snapshot" in snapshot and len(snapshot) == 1:
            snapshot = snapshot["snapshot"]
        decoded = _decode(snapshot)
        _validate_snapshot(decoded)
        _normalize_state(decoded["state"])
        _normalize_cache(decoded["cache"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        return jsonify(error=f"Invalid snapshot: {exc}"), 400

    with _lock:
        STATE.clear()
        STATE.update(decoded["state"])
        CACHE.clear()
        CACHE.update(decoded["cache"])
        MODELS.clear()
        MODELS.update(decoded["models"])

        return jsonify(
            status="restored",
            state=_encode(STATE),
            cache_entries=len(CACHE),
            models=[str(key) for key in MODELS.keys()],
        )


@app.route("/")
def index():
    return render_template(
        "index.html",
        state=STATE if isinstance(STATE, dict) else {},
        cache=_encode(CACHE),
        models=_encode(MODELS),
    )


if __name__ == "__main__":
    app.run()
