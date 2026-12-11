import copy
import hmac
import os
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
    "default_locale": "en-US",
}

REGISTERED_MODELS = {
    "classifier_v1": {
        "type": "classification",
        "version": "1.0.0",
        "active": True,
    }
}

ALLOWED_SNAPSHOT_KEYS = {"state", "cache", "registered_models"}


def _is_admin_authorized():
    expected_token = os.environ.get("ADMIN_API_KEY")
    if not expected_token:
        return True

    provided = request.headers.get("X-Admin-Token", "")
    if not provided:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            provided = auth_header[len("Bearer "):].strip()

    if not provided:
        return False
    return hmac.compare_digest(provided, expected_token)


def _validate_snapshot(data):
    if not isinstance(data, dict):
        raise ValueError("Snapshot must be a mapping/object.")

    unknown_keys = set(data.keys()) - ALLOWED_SNAPSHOT_KEYS
    if unknown_keys:
        raise ValueError(f"Unexpected top-level keys: {', '.join(sorted(unknown_keys))}")

    missing_keys = ALLOWED_SNAPSHOT_KEYS - set(data.keys())
    if missing_keys:
        raise ValueError(f"Missing required snapshot keys: {', '.join(sorted(missing_keys))}")

    state = data["state"]
    if not isinstance(state, dict):
        raise ValueError("'state' must be a mapping/object.")

    if "version" in state and (not isinstance(state["version"], int) or isinstance(state["version"], bool)):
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
            isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool)
            for k, v in counters.items()
        ):
            raise ValueError("'state.counters' must map strings to integers.")

    cache = data["cache"]
    if not isinstance(cache, dict) or not all(isinstance(k, str) for k in cache.keys()):
        raise ValueError("'cache' must be a mapping with string keys.")

    models = data["registered_models"]
    if not isinstance(models, dict) or not all(
        isinstance(k, str) and isinstance(v, dict) for k, v in models.items()
    ):
        raise ValueError("'registered_models' must map model names to configuration objects.")

    return copy.deepcopy(state), copy.deepcopy(cache), copy.deepcopy(models)


def _extract_snapshot_payload():
    if "file" in request.files:
        uploaded = request.files["file"]
        raw_text = uploaded.read().decode("utf-8")
        return yaml.safe_load(raw_text)

    if "snapshot" in request.form:
        raw_text = request.form["snapshot"]
        return yaml.safe_load(raw_text)

    if request.is_json:
        json_data = request.get_json(silent=True)
        if json_data is None:
            raise ValueError("Invalid JSON payload.")
        if isinstance(json_data, dict) and set(json_data.keys()) == {"snapshot"} and isinstance(json_data["snapshot"], str):
            return yaml.safe_load(json_data["snapshot"])
        return json_data

    raw_text = request.get_data(as_text=True)
    if not raw_text or not raw_text.strip():
        raise ValueError("Empty snapshot payload.")
    return yaml.safe_load(raw_text)


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    if not _is_admin_authorized():
        return jsonify({"error": "Unauthorized"}), 401

    with _STATE_LOCK:
        snapshot = {
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "registered_models": copy.deepcopy(REGISTERED_MODELS),
        }

    download = request.args.get("download", "").lower() in ("1", "true", "yes")
    fmt = request.args.get("format", "yaml").lower()

    if fmt == "json":
        response = jsonify(snapshot)
        if download:
            response.headers["Content-Disposition"] = 'attachment; filename="backup.json"'
        return response, 200

    serialized = yaml.safe_dump(snapshot, sort_keys=False, allow_unicode=True)
    headers = {}
    if download:
        headers["Content-Disposition"] = 'attachment; filename="backup.yaml"'
    return Response(serialized, status=200, mimetype="application/x-yaml", headers=headers)


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    if not _is_admin_authorized():
        return jsonify({"error": "Unauthorized"}), 401

    try:
        parsed = _extract_snapshot_payload()
        new_state, new_cache, new_models = _validate_snapshot(parsed)
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        return jsonify({"error": f"Failed to parse snapshot: {exc}"}), 400
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    with _STATE_LOCK:
        STATE.clear()
        STATE.update(new_state)
        CACHE.clear()
        CACHE.update(new_cache)
        REGISTERED_MODELS.clear()
        REGISTERED_MODELS.update(new_models)

        restored_snapshot = {
            "status": "restored",
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "registered_models": copy.deepcopy(REGISTERED_MODELS),
        }

    return jsonify(restored_snapshot), 200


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


if __name__ == "__main__":
    app.run()
