import copy
import hmac
import io
import json
import os
import threading
import zipfile
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB request limit

MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024
SCHEMA_VERSION = 1

_STATE_LOCK = threading.RLock()

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

CACHE = {
    "status_banner": "All systems operational",
    "config_ttl_seconds": 300,
}

REGISTERED_MODELS = {
    "default_classifier": {
        "version": "1.0.0",
        "type": "classification",
        "enabled": True,
        "parameters": {"threshold": 0.5},
    }
}


def _require_admin(view_func):
    """Enforce admin API key when ADMIN_API_KEY is configured in the environment."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        expected_key = os.environ.get("ADMIN_API_KEY")
        if expected_key:
            provided_key = request.headers.get("X-Admin-Key", "")
            if not provided_key:
                auth_header = request.headers.get("Authorization", "")
                if auth_header.startswith("Bearer "):
                    provided_key = auth_header[7:]
            if not hmac.compare_digest(provided_key, expected_key):
                return jsonify({"error": "Unauthorized"}), 401
        return view_func(*args, **kwargs)

    return wrapped


def _build_snapshot():
    """Return a JSON-serializable snapshot of runtime state, cache, and registered models."""
    with _STATE_LOCK:
        return {
            "schema_version": SCHEMA_VERSION,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "models": copy.deepcopy(REGISTERED_MODELS),
        }


def _validate_snapshot(data):
    """Validate snapshot structure and types. Returns (validated_dict, error_message)."""
    if not isinstance(data, dict):
        return None, "Snapshot payload must be a JSON object."

    if "schema_version" in data:
        sv = data["schema_version"]
        if isinstance(sv, bool) or not isinstance(sv, int) or sv != SCHEMA_VERSION:
            return None, f"Unsupported schema_version: expected {SCHEMA_VERSION}."

    for section in ("state", "cache", "models"):
        if section not in data:
            return None, f"Missing required section: '{section}'."
        if not isinstance(data[section], dict):
            return None, f"Section '{section}' must be a JSON object."

    state = data["state"]
    if "version" in state:
        if isinstance(state["version"], bool) or not isinstance(state["version"], int):
            return None, "state.version must be an integer."

    if "feature_flags" in state:
        flags = state["feature_flags"]
        if not isinstance(flags, dict) or not all(
            isinstance(k, str) and isinstance(v, bool) for k, v in flags.items()
        ):
            return None, "state.feature_flags must be an object mapping strings to booleans."

    if "counters" in state:
        counters = state["counters"]
        if not isinstance(counters, dict) or not all(
            isinstance(k, str) and not isinstance(v, bool) and isinstance(v, int)
            for k, v in counters.items()
        ):
            return None, "state.counters must be an object mapping strings to integers."

    cache = data["cache"]
    if not all(isinstance(k, str) for k in cache.keys()):
        return None, "cache keys must be strings."

    models = data["models"]
    if not all(isinstance(k, str) and isinstance(v, dict) for k, v in models.items()):
        return None, "models must be an object mapping model names to configuration objects."

    # Verify the entire payload is strictly JSON-serializable
    try:
        json.dumps({"state": state, "cache": cache, "models": models})
    except (TypeError, ValueError) as exc:
        return None, f"Snapshot contains non-JSON-serializable values: {exc}"

    return {
        "state": copy.deepcopy(state),
        "cache": copy.deepcopy(cache),
        "models": copy.deepcopy(models),
    }, None


def _parse_zip_snapshot(raw_bytes):
    """Safely read snapshot.json from an in-memory zip archive without extracting to disk."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
            if "snapshot.json" not in zf.namelist():
                return None, "Archive must contain 'snapshot.json'."
            info = zf.getinfo("snapshot.json")
            if info.file_size > MAX_SNAPSHOT_BYTES:
                return None, "Snapshot inside archive exceeds maximum allowed size."
            content = zf.read(info)
    except zipfile.BadZipFile:
        return None, "Invalid zip archive."

    try:
        return json.loads(content.decode("utf-8")), None
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"Invalid JSON in snapshot.json: {exc}"


def _extract_snapshot_from_request():
    """Extract and parse a snapshot from JSON body, plain JSON string, multipart file, or zip archive."""
    if "file" in request.files:
        uploaded = request.files["file"]
        raw_bytes = uploaded.read(MAX_SNAPSHOT_BYTES + 1)
        if len(raw_bytes) > MAX_SNAPSHOT_BYTES:
            return None, "Uploaded snapshot exceeds maximum allowed size."
        filename = (uploaded.filename or "").lower()
        if filename.endswith(".zip") or raw_bytes[:4] == b"PK\x03\x04":
            return _parse_zip_snapshot(raw_bytes)
        try:
            return json.loads(raw_bytes.decode("utf-8")), None
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return None, f"Invalid JSON file: {exc}"

    content_type = (request.content_type or "").lower()
    if "application/zip" in content_type:
        raw_bytes = request.get_data()
        if len(raw_bytes) > MAX_SNAPSHOT_BYTES:
            return None, "Archive exceeds maximum allowed size."
        return _parse_zip_snapshot(raw_bytes)

    if request.is_json:
        payload = request.get_json(silent=True)
        if payload is None:
            return None, "Malformed JSON body."
        if isinstance(payload, dict) and "snapshot" in payload and len(payload) == 1:
            inner = payload["snapshot"]
            if isinstance(inner, str):
                try:
                    return json.loads(inner), None
                except json.JSONDecodeError as exc:
                    return None, f"Invalid JSON in 'snapshot' string: {exc}"
            return inner, None
        return payload, None

    raw_text = request.get_data(as_text=True).strip()
    if raw_text:
        try:
            return json.loads(raw_text), None
        except json.JSONDecodeError as exc:
            return None, f"Invalid JSON payload: {exc}"

    return None, "No snapshot payload provided."


@app.route("/api/admin/backup", methods=["GET"])
@_require_admin
def backup_state():
    snapshot = _build_snapshot()
    output_format = request.args.get("format", "json").lower()
    download = request.args.get("download", "").lower() in ("1", "true", "yes")

    if output_format == "zip":
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("snapshot.json", json.dumps(snapshot, indent=2))
        buffer.seek(0)
        return Response(
            buffer.getvalue(),
            mimetype="application/zip",
            headers={"Content-Disposition": 'attachment; filename="app-backup.zip"'},
        )

    if output_format != "json":
        return jsonify({"error": "Unsupported format. Use 'json' or 'zip'."}), 400

    json_body = json.dumps(snapshot, indent=2)
    headers = {}
    if download:
        headers["Content-Disposition"] = 'attachment; filename="app-backup.json"'
    return Response(json_body, mimetype="application/json", headers=headers)


@app.route("/api/admin/restore", methods=["POST"])
@_require_admin
def restore_state():
    raw_snapshot, parse_error = _extract_snapshot_from_request()
    if parse_error:
        return jsonify({"error": parse_error}), 400

    validated, validation_error = _validate_snapshot(raw_snapshot)
    if validation_error:
        return jsonify({"error": validation_error}), 400

    with _STATE_LOCK:
        STATE.clear()
        STATE.update(validated["state"])

        CACHE.clear()
        CACHE.update(validated["cache"])

        REGISTERED_MODELS.clear()
        REGISTERED_MODELS.update(validated["models"])

        restored_snapshot = {
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "models": copy.deepcopy(REGISTERED_MODELS),
        }

    return jsonify({"status": "restored", **restored_snapshot}), 200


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
