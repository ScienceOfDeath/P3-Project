from flask import Flask, render_template, request, jsonify
import copy
import json

app = Flask(__name__)

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

CACHE = {}
MODELS = {}


def register_model(name, model):
    MODELS[name] = model
    return model


def unregister_model(name):
    return MODELS.pop(name, None)


def cache_set(key, value):
    CACHE[key] = value


def cache_get(key, default=None):
    return CACHE.get(key, default)


def _replace_dict(target, source):
    if not isinstance(target, dict) or not isinstance(source, dict):
        raise ValueError("Snapshot sections must be objects")

    target.clear()
    for key, value in source.items():
        target[key] = copy.deepcopy(value)


def _extract_snapshot(payload):
    if not isinstance(payload, dict):
        return None

    if "snapshot" in payload:
        if not isinstance(payload["snapshot"], dict):
            return None
        return payload["snapshot"]

    return payload


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    snapshot = {
        "state": copy.deepcopy(STATE),
        "cache": copy.deepcopy(CACHE),
        "models": copy.deepcopy(MODELS),
    }
    return jsonify(snapshot)


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    payload = request.get_json(force=True, silent=True)

    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return jsonify({"status": "error", "message": "Invalid JSON snapshot"}), 400

    if payload is None:
        raw = request.form.get("snapshot") or request.data
        if raw:
            try:
                payload = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                return jsonify({"status": "error", "message": "Invalid JSON snapshot"}), 400

    snapshot = _extract_snapshot(payload)
    if not isinstance(snapshot, dict):
        return jsonify({"status": "error", "message": "Snapshot must be a JSON object"}), 400

    for key in ("state", "runtime_state", "cache", "models", "registered_models"):
        if key in snapshot and not isinstance(snapshot[key], dict):
            return jsonify({"status": "error", "message": f"{key} must be a JSON object"}), 400

    state_source = None
    for key in ("state", "runtime_state"):
        if key in snapshot:
            state_source = snapshot[key]
            break

    cache_source = snapshot.get("cache")

    models_source = None
    for key in ("models", "registered_models"):
        if key in snapshot:
            models_source = snapshot[key]
            break

    if state_source is None and cache_source is None and models_source is None:
        return jsonify({"status": "error", "message": "Snapshot must include state, cache, or models"}), 400

    restored = []
    try:
        if state_source is not None:
            _replace_dict(STATE, state_source)
            restored.append("state")

        if cache_source is not None:
            _replace_dict(CACHE, cache_source)
            restored.append("cache")

        if models_source is not None:
            _replace_dict(MODELS, models_source)
            restored.append("models")
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    return jsonify({"status": "ok", "restored": restored})


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)


if __name__ == "__main__":
    app.run()
