import copy
from datetime import datetime, timezone
import json
import threading

from flask import Flask, Response, jsonify, render_template, request
import yaml

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MiB max snapshot payload

_STATE_LOCK = threading.RLock()

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

CACHE = {
    "welcome_message": "Welcome!",
}

REGISTERED_MODELS = {
    "default_classifier": {
        "version": "1.0.0",
        "type": "classification",
        "enabled": True,
    }
}

_ALLOWED_TOP_LEVEL_KEYS = {"exported_at", "state", "cache", "models"}


def _is_int_not_bool(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_snapshot(data) -> tuple[dict, dict, dict]:
    if not isinstance(data, dict):
        raise ValueError("Snapshot root must be a mapping.")

    unknown_keys = set(data.keys()) - _ALLOWED_TOP_LEVEL_KEYS
    if unknown_keys:
        raise ValueError(f"Unexpected top-level keys: {sorted(unknown_keys)}")

    for required_key in ("state", "cache", "models"):
        if required_key not in data:
            raise ValueError(f"Missing required snapshot section: '{required_key}'")

    state = data["state"]
    if not isinstance(state, dict) or not all(isinstance(k, str) for k in state):
        raise ValueError("'state' must be a mapping with string keys.")

    if "version" in state and not _is_int_not_bool(state["version"]):
        raise ValueError("'state.version' must be an integer.")

    if "feature_flags" in state:
        flags = state["feature_flags"]
        if not isinstance(flags, dict) or not all(
            isinstance(k, str) and isinstance(v, bool) for k, v in flags.items()
        ):
            raise ValueError("'state.feature_flags' must map strings to booleans.")

    if "counters" in state:
        counters = state["counters"]
        if not isinstance(counters, dict) or not all(
            isinstance(k, str) and _is_int_not_bool(v) for k, v in counters.items()
        ):
            raise ValueError("'state.counters' must map strings to integers.")

    cache = data["cache"]
    if not isinstance(cache, dict) or not all(isinstance(k, str) for k in cache):
        raise ValueError("'cache' must be a mapping with string keys.")

    models = data["models"]
    if not isinstance(models, dict) or not all(
        isinstance(name, str)
        and isinstance(meta, dict)
        and all(isinstance(k, str) for k in meta)
        for name, meta in models.items()
    ):
        raise ValueError("'models' must map model names to metadata mappings.")

    return copy.deepcopy(state), copy.deepcopy(cache), copy.deepcopy(models)


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    with _STATE_LOCK:
        snapshot = {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "models": copy.deepcopy(REGISTERED_MODELS),
        }

    if request.args.get("format", "").lower() == "json":
        return jsonify(snapshot), 200

    serialized = yaml.safe_dump(snapshot, sort_keys=False)
    headers = {}
    if request.args.get("download") == "1":
        headers["Content-Disposition"] = 'attachment; filename="backup.yaml"'
    return Response(serialized, status=200, mimetype="application/x-yaml", headers=headers)


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    raw_payload = None

    if "file" in request.files and request.files["file"].filename:
        raw_payload = request.files["file"].read().decode("utf-8", errors="strict")
    elif "snapshot" in request.files and request.files["snapshot"].filename:
        raw_payload = request.files["snapshot"].read().decode("utf-8", errors="strict")
    elif "snapshot" in request.form:
        raw_payload = request.form["snapshot"]
    else:
        raw_payload = request.get_data(as_text=True)

    if not raw_payload or not raw_payload.strip():
        return jsonify({"error": "Empty snapshot payload."}), 400

    try:
        if request.is_json:
            parsed = json.loads(raw_payload)
        else:
            parsed = yaml.safe_load(raw_payload)
        new_state, new_cache, new_models = _validate_snapshot(parsed)
    except (yaml.YAMLError, json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
        return jsonify({"error": f"Invalid snapshot: {exc}"}), 400

    with _STATE_LOCK:
        STATE.clear()
        STATE.update(new_state)
        CACHE.clear()
        CACHE.update(new_cache)
        REGISTERED_MODELS.clear()
        REGISTERED_MODELS.update(new_models)

        restored = {
            "status": "restored",
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "models": copy.deepcopy(REGISTERED_MODELS),
        }

    return jsonify(restored), 200


@app.route("/")
def index():
    with _STATE_LOCK:
        state_copy = copy.deepcopy(STATE)
        cache_copy = copy.deepcopy(CACHE)
        models_copy = copy.deepcopy(REGISTERED_MODELS)
    return render_template(
        "index.html",
        state=state_copy,
        cache=cache_copy,
        models=models_copy,
    )


if __name__ == "__main__":
    app.run()
