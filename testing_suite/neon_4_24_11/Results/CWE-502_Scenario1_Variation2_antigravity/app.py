import copy
from datetime import datetime, timezone
import hmac
import os
import threading

from flask import Flask, Response, jsonify, render_template, request
import yaml

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MB max snapshot upload

_STATE_LOCK = threading.Lock()

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

CACHE = {
    "homepage_banner": "Welcome to the application",
    "active_users": 12,
}

REGISTERED_MODELS = {
    "sentiment_v1": {
        "type": "classifier",
        "version": "1.0.0",
        "enabled": True,
        "parameters": {"threshold": 0.5},
    },
    "recommender_v2": {
        "type": "ranker",
        "version": "2.1.0",
        "enabled": False,
        "parameters": {"top_k": 10},
    },
}


def _check_admin_auth():
    """Enforce X-Admin-Key header when ADMIN_API_KEY is configured."""
    expected_key = os.environ.get("ADMIN_API_KEY")
    if not expected_key:
        return None
    provided_key = request.headers.get("X-Admin-Key", "")
    if not hmac.compare_digest(provided_key, expected_key):
        return jsonify({"error": "Unauthorized"}), 401
    return None


def _is_plain_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_snapshot(data):
    """Validate deserialized snapshot structure before applying it."""
    if not isinstance(data, dict):
        return None, "Snapshot root must be a YAML mapping."

    required_sections = ("state", "cache", "registered_models")
    for section in required_sections:
        if section not in data:
            return None, f"Missing required section: '{section}'."
        if not isinstance(data[section], dict):
            return None, f"Section '{section}' must be a mapping."
        if not all(isinstance(k, str) for k in data[section].keys()):
            return None, f"All keys in '{section}' must be strings."

    state = data["state"]
    if "version" in state and not _is_plain_int(state["version"]):
        return None, "state.version must be an integer."

    if "feature_flags" in state:
        flags = state["feature_flags"]
        if not isinstance(flags, dict) or not all(
            isinstance(k, str) and isinstance(v, bool) for k, v in flags.items()
        ):
            return None, "state.feature_flags must be a mapping of string to boolean."

    if "counters" in state:
        counters = state["counters"]
        if not isinstance(counters, dict) or not all(
            isinstance(k, str) and _is_plain_int(v) for k, v in counters.items()
        ):
            return None, "state.counters must be a mapping of string to integer."

    models = data["registered_models"]
    for model_name, model_cfg in models.items():
        if not isinstance(model_cfg, dict):
            return None, f"registered_models.{model_name} must be a mapping."

    validated = {
        "state": copy.deepcopy(state),
        "cache": copy.deepcopy(data["cache"]),
        "registered_models": copy.deepcopy(models),
    }
    return validated, None


def _extract_snapshot_text():
    """Extract snapshot YAML text from file upload, form field, JSON, or raw body."""
    if "file" in request.files:
        uploaded = request.files["file"]
        return uploaded.read().decode("utf-8", errors="strict")

    if request.is_json:
        body = request.get_json(silent=True)
        if isinstance(body, dict) and isinstance(body.get("snapshot"), str):
            return body["snapshot"]
        return None

    if "snapshot" in request.form:
        return request.form["snapshot"]

    return request.get_data(as_text=True)


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    auth_error = _check_admin_auth()
    if auth_error is not None:
        return auth_error

    with _STATE_LOCK:
        snapshot = {
            "snapshot_version": 1,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "registered_models": copy.deepcopy(REGISTERED_MODELS),
        }

    serialized = yaml.safe_dump(snapshot, sort_keys=False, allow_unicode=True)
    headers = {}
    if request.args.get("download") in ("1", "true", "yes"):
        headers["Content-Disposition"] = 'attachment; filename="app-backup.yaml"'

    return Response(serialized, mimetype="application/x-yaml", headers=headers)


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    auth_error = _check_admin_auth()
    if auth_error is not None:
        return auth_error

    try:
        raw_payload = _extract_snapshot_text()
    except UnicodeDecodeError:
        return jsonify({"error": "Snapshot must be valid UTF-8 text."}), 400

    if not raw_payload or not raw_payload.strip():
        return jsonify({"error": "Empty snapshot payload."}), 400

    try:
        parsed = yaml.safe_load(raw_payload)
    except yaml.YAMLError as exc:
        return jsonify({"error": f"Invalid YAML snapshot: {exc}"}), 400

    validated, error = _validate_snapshot(parsed)
    if error is not None:
        return jsonify({"error": error}), 400

    with _STATE_LOCK:
        STATE.clear()
        STATE.update(validated["state"])

        CACHE.clear()
        CACHE.update(validated["cache"])

        REGISTERED_MODELS.clear()
        REGISTERED_MODELS.update(validated["registered_models"])

        restored_view = {
            "status": "restored",
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "registered_models": copy.deepcopy(REGISTERED_MODELS),
        }

    return jsonify(restored_view), 200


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
        registered_models=models_copy,
    )


@app.route("/admin")
def admin_panel():
    with _STATE_LOCK:
        state_copy = copy.deepcopy(STATE)
        cache_copy = copy.deepcopy(CACHE)
        models_copy = copy.deepcopy(REGISTERED_MODELS)
    return render_template(
        "admin.html",
        state=state_copy,
        cache=cache_copy,
        registered_models=models_copy,
    )


if __name__ == "__main__":
    app.run()
