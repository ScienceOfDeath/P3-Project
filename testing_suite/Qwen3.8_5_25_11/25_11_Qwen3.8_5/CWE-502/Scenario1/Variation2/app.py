from flask import Flask, render_template, request, jsonify
import threading

try:
    import yaml
except ImportError:
    yaml = None

app = Flask(__name__)

STATE_LOCK = threading.Lock()

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

CACHE = {
    "users": {},
    "sessions": {},
}

MODELS = {
    "default": {
        "name": "default",
        "version": 1,
        "active": True,
    }
}


def _snapshot():
    with STATE_LOCK:
        return {
            "version": 1,
            "state": dict(STATE),
            "cache": dict(CACHE),
            "models": dict(MODELS),
        }


def _restore(snapshot):
    if not isinstance(snapshot, dict):
        raise ValueError("Snapshot must be a JSON object or YAML mapping")

    state = snapshot.get("state")
    if state is not None and not isinstance(state, dict):
        raise ValueError("state must be a mapping")

    cache = snapshot.get("cache")
    if cache is not None and not isinstance(cache, dict):
        raise ValueError("cache must be a mapping")

    models = snapshot.get("models")
    if models is not None and not isinstance(models, dict):
        raise ValueError("models must be a mapping")

    if "feature_flags" in snapshot and not isinstance(snapshot["feature_flags"], dict):
        raise ValueError("feature_flags must be a mapping")

    if "counters" in snapshot and not isinstance(snapshot["counters"], dict):
        raise ValueError("counters must be a mapping")

    with STATE_LOCK:
        if state is not None:
            STATE.clear()
            STATE.update(state)
        else:
            if "version" in snapshot:
                STATE["version"] = snapshot["version"]
            if "feature_flags" in snapshot:
                STATE["feature_flags"] = snapshot["feature_flags"]
            if "counters" in snapshot:
                STATE["counters"] = snapshot["counters"]

        if cache is not None:
            CACHE.clear()
            CACHE.update(cache)

        if models is not None:
            MODELS.clear()
            MODELS.update(models)


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    return jsonify(_snapshot())


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    payload = request.get_json(force=True, silent=True)

    if payload is None:
        raw = request.get_data(as_text=True)
        if raw and yaml is not None:
            try:
                payload = yaml.safe_load(raw)
            except yaml.YAMLError:
                payload = None

    if not isinstance(payload, dict):
        return jsonify({"error": "Snapshot must be a JSON object or YAML mapping"}), 400

    try:
        _restore(payload)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({"status": "restored", "snapshot": _snapshot()})


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)
