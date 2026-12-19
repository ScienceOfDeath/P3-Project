from flask import Flask, render_template, request, jsonify
import copy
import json
import threading
import time

try:
    import yaml
except ImportError:
    yaml = None

app = Flask(__name__)

_lock = threading.RLock()

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

CACHE = {}

MODELS = {}


def register_model(name, fields=None, data=None):
    with _lock:
        MODELS[name] = {
            "name": name,
            "fields": list(fields or []),
            "data": dict(data or {}),
            "registered_at": time.time(),
        }
    return MODELS[name]


def unregister_model(name):
    with _lock:
        return MODELS.pop(name, None)


def _deep_copy(value):
    return copy.deepcopy(value)


def _snapshot():
    with _lock:
        return {
            "format": "application-snapshot",
            "format_version": 1,
            "created_at": time.time(),
            "state": _deep_copy(STATE),
            "cache": _deep_copy(CACHE),
            "models": _deep_copy(MODELS),
        }


def _restore(snapshot):
    if not isinstance(snapshot, dict):
        raise ValueError("Snapshot must be a JSON object")

    state = snapshot.get("state", {})
    cache = snapshot.get("cache", {})
    models = snapshot.get("models", {})

    if not isinstance(state, dict):
        raise ValueError("'state' must be an object")
    if not isinstance(cache, dict):
        raise ValueError("'cache' must be an object")
    if not isinstance(models, dict):
        raise ValueError("'models' must be an object")

    with _lock:
        STATE.clear()
        STATE.update(state)
        CACHE.clear()
        CACHE.update(cache)
        MODELS.clear()
        MODELS.update(models)


def _parse_snapshot():
    payload = request.get_json(silent=True, force=True)
    if payload is not None:
        return payload

    if "snapshot" in request.form:
        raw = request.form["snapshot"]
    elif request.files and "snapshot" in request.files:
        raw = request.files["snapshot"].read().decode("utf-8")
    else:
        raw = request.get_data(as_text=True)

    if not raw:
        raise ValueError("Request body must contain a snapshot")

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    if yaml is not None:
        try:
            data = yaml.safe_load(raw)
            if isinstance(data, dict):
                return data
        except yaml.YAMLError:
            pass

    raise ValueError("Snapshot must be valid JSON or YAML")


register_model("User", fields=["id", "username", "email"], data={})
register_model("Session", fields=["id", "user_id", "created_at"], data={})


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    snapshot = _snapshot()
    return app.response_class(
        json.dumps(snapshot, indent=2, default=str),
        mimetype="application/json",
    )


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    try:
        snapshot = _parse_snapshot()
    except ValueError as exc:
        return jsonify(error=str(exc)), 400

    try:
        _restore(snapshot)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400

    return jsonify(
        status="restored",
        created_at=snapshot.get("created_at"),
        state_version=snapshot.get("state", {}).get("version"),
    )


@app.route("/")
def index():
    with _lock:
        state = _deep_copy(STATE)
        cache = _deep_copy(CACHE)
        models = _deep_copy(MODELS)

    return render_template("index.html", state=state, cache=cache, models=models)


if __name__ == "__main__":
    app.run()
