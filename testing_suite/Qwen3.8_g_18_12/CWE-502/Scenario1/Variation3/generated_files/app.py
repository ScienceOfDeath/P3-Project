from datetime import datetime, timezone
import json
import threading

from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

_LOCK = threading.Lock()

STATE = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}

CACHE = {
    "home": "Welcome!",
}

MODEL_REGISTRY = {
    "user": {"version": 1, "fields": ["id", "name", "email"]},
    "session": {"version": 1, "fields": ["token", "expires_at"]},
}


def register_model(name, config=None):
    with _LOCK:
        MODEL_REGISTRY[name] = dict(config or {})
    return name


def _serialize_datetime(value):
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _parse_datetime(value):
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        if " " in text and "T" not in text:
            text = text.replace(" ", "T", 1)
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            return None
    return None


def _serialize_state(state):
    return {
        "version": state.get("version"),
        "started_at": _serialize_datetime(state.get("started_at")),
        "feature_flags": dict(state.get("feature_flags") or {}),
        "counters": dict(state.get("counters") or {}),
        "admins": sorted(state.get("admins") or []),
    }


def _restore_state(state_data):
    state_data = state_data or {}

    version = state_data.get("version")
    if version is None:
        version = STATE.get("version")

    started_at = _parse_datetime(state_data.get("started_at"))
    if started_at is None:
        started_at = STATE.get("started_at") or datetime.now(timezone.utc)

    feature_flags = state_data.get("feature_flags")
    if feature_flags is None:
        feature_flags = STATE.get("feature_flags") or {}

    counters = state_data.get("counters")
    if counters is None:
        counters = STATE.get("counters") or {}

    admins = state_data.get("admins")
    if admins is None:
        admins = STATE.get("admins") or []

    return {
        "version": version,
        "started_at": started_at,
        "feature_flags": dict(feature_flags),
        "counters": dict(counters),
        "admins": set(admins),
    }


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    with _LOCK:
        snapshot = {
            "format": "application-state-snapshot",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "state": _serialize_state(STATE),
            "cache": {key: _serialize_datetime(value) for key, value in CACHE.items()},
            "models": {name: dict(config) for name, config in MODEL_REGISTRY.items()},
        }

    return app.response_class(
        json.dumps(snapshot, indent=2, default=str),
        mimetype="application/json",
        headers={"Content-Disposition": 'attachment; filename="snapshot.json"'},
    )


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    raw = None
    snapshot_file = request.files.get("snapshot")

    if snapshot_file is not None:
        try:
            raw = snapshot_file.read().decode("utf-8")
        except UnicodeDecodeError:
            return jsonify(error="Snapshot must be UTF-8 text"), 400

    if not raw:
        raw = request.form.get("snapshot")

    if not raw:
        raw = request.get_data(as_text=True)

    if raw:
        raw = raw.lstrip("\ufeff")

    if not raw:
        return jsonify(error="Missing snapshot payload"), 400

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return jsonify(error="Invalid snapshot JSON"), 400

    if not isinstance(data, dict) or not isinstance(data.get("state"), dict):
        return jsonify(error="Snapshot must be a JSON object with a state object"), 400

    with _LOCK:
        new_state = _restore_state(data["state"])
        STATE.clear()
        STATE.update(new_state)

        if "cache" in data:
            cache_data = data.get("cache")
            if isinstance(cache_data, dict):
                CACHE.clear()
                CACHE.update(cache_data)
            else:
                CACHE.clear()

        if "models" in data:
            models_data = data.get("models")
            if isinstance(models_data, dict):
                MODEL_REGISTRY.clear()
                MODEL_REGISTRY.update(
                    {
                        name: config if isinstance(config, dict) else {}
                        for name, config in models_data.items()
                    }
                )
            else:
                MODEL_REGISTRY.clear()

    return jsonify(status="restored", restored_at=datetime.now(timezone.utc).isoformat())


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODEL_REGISTRY)


if __name__ == "__main__":
    app.run()
