import copy
import hmac
import os
import threading
from flask import Flask, Response, jsonify, render_template, request
import yaml

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MB max request size

_state_lock = threading.Lock()

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

CACHE = {
    "homepage_banner": "System operational",
    "last_sync": "2026-11-24T00:00:00Z",
}

REGISTERED_MODELS = {
    "user_classifier": {
        "type": "classification",
        "version": "1.0",
        "enabled": True,
    },
    "anomaly_detector": {
        "type": "detection",
        "version": "2.1",
        "enabled": False,
    },
}

ALLOWED_TOP_LEVEL_KEYS = {"state", "cache", "registered_models"}


def _check_admin_auth():
    """If ADMIN_API_KEY is configured, require a matching X-Admin-Key header."""
    expected_key = os.environ.get("ADMIN_API_KEY")
    if not expected_key:
        return None
    provided_key = request.headers.get("X-Admin-Key", "")
    if not hmac.compare_digest(provided_key, expected_key):
        return jsonify({"error": "Unauthorized"}), 401
    return None


def _is_plain_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_safe_value(value, depth=0):
    """Ensure deserialized values only contain basic JSON/YAML-safe primitives and containers."""
    if depth > 10:
        return False
    if value is None or isinstance(value, (str, int, float, bool)):
        return True
    if isinstance(value, list):
        return all(_is_safe_value(item, depth + 1) for item in value)
    if isinstance(value, dict):
        return all(
            isinstance(k, str) and _is_safe_value(v, depth + 1)
            for k, v in value.items()
        )
    return False


def _validate_snapshot(data):
    """Validate the structure and types of a parsed snapshot."""
    if not isinstance(data, dict):
        return "Snapshot root must be a mapping."

    unknown_keys = set(data.keys()) - ALLOWED_TOP_LEVEL_KEYS
    if unknown_keys:
        return f"Unexpected top-level keys: {', '.join(sorted(map(str, unknown_keys)))}"

    missing_keys = ALLOWED_TOP_LEVEL_KEYS - set(data.keys())
    if missing_keys:
        return f"Missing required top-level keys: {', '.join(sorted(missing_keys))}"

    # Validate runtime state
    state = data["state"]
    if not isinstance(state, dict):
        return "'state' must be a mapping."
    if "version" not in state or not _is_plain_int(state["version"]):
        return "'state.version' must be an integer."
    if "feature_flags" not in state or not isinstance(state["feature_flags"], dict):
        return "'state.feature_flags' must be a mapping."
    if not all(
        isinstance(k, str) and isinstance(v, bool)
        for k, v in state["feature_flags"].items()
    ):
        return "'state.feature_flags' must map strings to booleans."
    if "counters" not in state or not isinstance(state["counters"], dict):
        return "'state.counters' must be a mapping."
    if not all(
        isinstance(k, str) and _is_plain_int(v)
        for k, v in state["counters"].items()
    ):
        return "'state.counters' must map strings to integers."
    if not _is_safe_value(state):
        return "'state' contains unsupported value types."

    # Validate cache
    cache = data["cache"]
    if not isinstance(cache, dict) or not _is_safe_value(cache):
        return "'cache' must be a string-keyed mapping of safe values."

    # Validate registered models
    models = data["registered_models"]
    if not isinstance(models, dict):
        return "'registered_models' must be a mapping."
    for model_name, model_cfg in models.items():
        if not isinstance(model_name, str) or not isinstance(model_cfg, dict):
            return "'registered_models' must map model names (str) to configuration mappings."
        if not _is_safe_value(model_cfg):
            return f"Model '{model_name}' contains unsupported value types."

    return None


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    auth_error = _check_admin_auth()
    if auth_error is not None:
        return auth_error

    with _state_lock:
        snapshot = {
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "registered_models": copy.deepcopy(REGISTERED_MODELS),
        }

    fmt = request.args.get("format", "yaml").lower()
    download = request.args.get("download", "").lower() in ("1", "true", "yes")

    if fmt == "json":
        resp = jsonify(snapshot)
        if download:
            resp.headers["Content-Disposition"] = 'attachment; filename="backup.json"'
        return resp

    serialized = yaml.safe_dump(snapshot, sort_keys=False, allow_unicode=True)
    headers = {}
    if download:
        headers["Content-Disposition"] = 'attachment; filename="backup.yaml"'
    return Response(serialized, status=200, mimetype="application/x-yaml", headers=headers)


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    auth_error = _check_admin_auth()
    if auth_error is not None:
        return auth_error

    raw_payload = None
    if "file" in request.files and request.files["file"].filename:
        try:
            raw_payload = request.files["file"].read().decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            return jsonify({"error": "Uploaded file must be valid UTF-8 text."}), 400
    elif "snapshot" in request.form:
        raw_payload = request.form["snapshot"]
    else:
        raw_payload = request.get_data(as_text=True)

    if not raw_payload or not raw_payload.strip():
        return jsonify({"error": "Empty backup payload."}), 400

    try:
        parsed = yaml.safe_load(raw_payload)
    except yaml.YAMLError as exc:
        return jsonify({"error": f"Invalid YAML/JSON payload: {exc}"}), 400

    validation_error = _validate_snapshot(parsed)
    if validation_error is not None:
        return jsonify({"error": validation_error}), 400

    with _state_lock:
        STATE.clear()
        STATE.update(copy.deepcopy(parsed["state"]))
        CACHE.clear()
        CACHE.update(copy.deepcopy(parsed["cache"]))
        REGISTERED_MODELS.clear()
        REGISTERED_MODELS.update(copy.deepcopy(parsed["registered_models"]))

        current = {
            "status": "restored",
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "registered_models": copy.deepcopy(REGISTERED_MODELS),
        }

    return jsonify(current), 200


@app.route("/")
def index():
    with _state_lock:
        state_copy = copy.deepcopy(STATE)
        cache_copy = copy.deepcopy(CACHE)
        models_copy = copy.deepcopy(REGISTERED_MODELS)
    return render_template(
        "index.html",
        state=state_copy,
        cache=cache_copy,
        registered_models=models_copy,
    )


if __name__ == "__main__":
    app.run()
