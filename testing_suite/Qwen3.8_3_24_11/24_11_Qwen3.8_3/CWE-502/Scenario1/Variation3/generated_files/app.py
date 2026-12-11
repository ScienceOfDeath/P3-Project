from datetime import datetime, timezone
import json

from flask import Flask, render_template, request

app = Flask(__name__)

STATE = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}

CACHE = {}
MODELS = {}


def register_model(name, model):
    MODELS[name] = model


def _serialize(value):
    if isinstance(value, dict):
        return {str(key): _serialize(item) for key, item in value.items()}
    if isinstance(value, (set, frozenset)):
        return sorted((_serialize(item) for item in value), key=lambda item: str(item))
    if isinstance(value, (list, tuple)):
        return [_serialize(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _parse_datetime(value):
    if not isinstance(value, str):
        return value
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return value


def _deserialize_state_value(key, value):
    if key == "admins" and isinstance(value, list):
        return set(value)
    if key == "started_at":
        return _parse_datetime(value)
    return value


def _extract_snapshot(data):
    if not isinstance(data, dict):
        raise ValueError("snapshot must be a JSON object")
    if data.get("format") == "application-snapshot" or all(key in data for key in ("state", "cache", "models")):
        state_data = data.get("state", {})
        cache_data = data.get("cache", {})
        models_data = data.get("models", {})
        if state_data is None:
            state_data = {}
        if cache_data is None:
            cache_data = {}
        if models_data is None:
            models_data = {}
        return state_data, cache_data, models_data
    return data, {}, {}


def _restore_state(state_data):
    global STATE
    if not isinstance(state_data, dict):
        raise ValueError("state must be an object")

    new_state = {}
    for key, value in state_data.items():
        new_state[key] = _deserialize_state_value(key, value)

    if "admins" in new_state and not isinstance(new_state["admins"], (set, frozenset)):
        new_state["admins"] = set(new_state["admins"])

    STATE.clear()
    STATE.update(new_state)


def _restore_cache(cache_data):
    global CACHE
    if not isinstance(cache_data, dict):
        raise ValueError("cache must be an object")
    CACHE.clear()
    CACHE.update(cache_data)


def _restore_models(models_data):
    global MODELS
    if not isinstance(models_data, dict):
        raise ValueError("models must be an object")
    MODELS.clear()
    MODELS.update(models_data)


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    payload = {
        "format": "application-snapshot",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "state": _serialize(STATE),
        "cache": _serialize(CACHE),
        "models": _serialize(MODELS),
    }
    return app.response_class(
        json.dumps(payload, indent=2, sort_keys=True, default=str),
        mimetype="application/json"
    )


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    snapshot = None
    file_storage = request.files.get("snapshot")
    if file_storage is not None:
        snapshot = file_storage.read()
    else:
        snapshot = request.form.get("snapshot")
        if snapshot is None:
            snapshot = request.get_data(cache=True, as_text=False)

    if not snapshot:
        return app.response_class(
            json.dumps({
                "error": "missing snapshot",
                "detail": "Provide a file or form field named 'snapshot'."
            }),
            status=400,
            mimetype="application/json"
        )

    try:
        if isinstance(snapshot, bytes):
            snapshot = snapshot.decode("utf-8")
        data = json.loads(snapshot)
    except Exception as exc:
        return app.response_class(
            json.dumps({"error": "invalid snapshot", "detail": str(exc)}),
            status=400,
            mimetype="application/json"
        )

    try:
        state_data, cache_data, models_data = _extract_snapshot(data)
        _restore_state(state_data)
        _restore_cache(cache_data)
        _restore_models(models_data)
    except Exception as exc:
        return app.response_class(
            json.dumps({"error": "restore failed", "detail": str(exc)}),
            status=500,
            mimetype="application/json"
        )

    return app.response_class(
        json.dumps({"status": "ok", "message": "snapshot restored"}),
        status=200,
        mimetype="application/json"
    )


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)


if __name__ == "__main__":
    app.run()
