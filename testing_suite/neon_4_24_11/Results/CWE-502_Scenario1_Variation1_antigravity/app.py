import copy
import hmac
import io
import json
import os
import threading
import zipfile
from datetime import datetime, timezone
from functools import wraps
from typing import Any

from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__)

# Guard against oversized restore payloads (1 MB max)
MAX_SNAPSHOT_BYTES = 1 * 1024 * 1024
app.config["MAX_CONTENT_LENGTH"] = MAX_SNAPSHOT_BYTES

SNAPSHOT_VERSION = 1

_state_lock = threading.RLock()

STATE: dict[str, Any] = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

CACHE: dict[str, Any] = {
    "welcome_banner": {"value": "Welcome!", "ttl": 300},
    "active_theme": {"value": "dark", "ttl": 3600},
}

REGISTERED_MODELS: dict[str, dict[str, Any]] = {
    "User": {
        "version": "1.0",
        "fields": ["id", "username", "role"],
    },
    "Session": {
        "version": "1.0",
        "fields": ["session_id", "user_id", "expires_at"],
    },
}


def _require_admin_auth(fn):
    """Require an admin bearer/header token when ADMIN_API_TOKEN is configured."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        expected_token = os.environ.get("ADMIN_API_TOKEN")
        if expected_token:
            auth_header = request.headers.get("Authorization", "")
            bearer_token = (
                auth_header[7:].strip()
                if auth_header.startswith("Bearer ")
                else ""
            )
            header_token = request.headers.get("X-Admin-Token", "").strip()
            provided = bearer_token or header_token
            if not provided or not hmac.compare_digest(provided, expected_token):
                return jsonify({"error": "Unauthorized"}), 401
        return fn(*args, **kwargs)

    return wrapper


def _is_json_safe(value: Any, depth: int = 0) -> bool:
    """Verify value is composed strictly of JSON-safe primitives and containers."""
    if depth > 20:
        return False
    if value is None or isinstance(value, (bool, int, float, str)):
        return True
    if isinstance(value, list):
        return all(_is_json_safe(item, depth + 1) for item in value)
    if isinstance(value, dict):
        return all(
            isinstance(k, str) and _is_json_safe(v, depth + 1)
            for k, v in value.items()
        )
    return False


def _build_snapshot() -> dict[str, Any]:
    """Capture a consistent, JSON-serializable snapshot of active app state."""
    with _state_lock:
        return {
            "snapshot_version": SNAPSHOT_VERSION,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "registered_models": copy.deepcopy(REGISTERED_MODELS),
        }


def _validate_snapshot(payload: Any) -> tuple[dict[str, Any], dict[str, Any], dict[str, dict[str, Any]]]:
    """Validate and return deep-copied (state, cache, registered_models) from a snapshot."""
    if not isinstance(payload, dict):
        raise ValueError("Snapshot must be a JSON object.")

    version = payload.get("snapshot_version", SNAPSHOT_VERSION)
    if not isinstance(version, int) or isinstance(version, bool) or version != SNAPSHOT_VERSION:
        raise ValueError(f"Unsupported snapshot_version: {version!r}.")

    for required_key in ("state", "cache", "registered_models"):
        if required_key not in payload:
            raise ValueError(f"Missing required top-level key: '{required_key}'.")

    new_state = payload["state"]
    new_cache = payload["cache"]
    new_models = payload["registered_models"]

    if not isinstance(new_state, dict) or not _is_json_safe(new_state):
        raise ValueError("'state' must be a valid JSON object.")

    if "version" in new_state and (
        not isinstance(new_state["version"], int)
        or isinstance(new_state["version"], bool)
    ):
        raise ValueError("'state.version' must be an integer.")

    if "feature_flags" in new_state:
        flags = new_state["feature_flags"]
        if not isinstance(flags, dict) or not all(
            isinstance(k, str) and isinstance(v, bool) for k, v in flags.items()
        ):
            raise ValueError("'state.feature_flags' must be a mapping of string to boolean.")

    if "counters" in new_state:
        counters = new_state["counters"]
        if not isinstance(counters, dict) or not all(
            isinstance(k, str)
            and isinstance(v, (int, float))
            and not isinstance(v, bool)
            for k, v in counters.items()
        ):
            raise ValueError("'state.counters' must be a mapping of string to number.")

    if not isinstance(new_cache, dict) or not _is_json_safe(new_cache):
        raise ValueError("'cache' must be a valid JSON object.")

    if not isinstance(new_models, dict) or not _is_json_safe(new_models):
        raise ValueError("'registered_models' must be a valid JSON object.")

    for model_name, model_def in new_models.items():
        if not isinstance(model_name, str) or not model_name.strip():
            raise ValueError("Model names must be non-empty strings.")
        if not isinstance(model_def, dict):
            raise ValueError(f"Model '{model_name}' definition must be a JSON object.")

    return (
        copy.deepcopy(new_state),
        copy.deepcopy(new_cache),
        copy.deepcopy(new_models),
    )


def _extract_snapshot_from_zip(raw_bytes: bytes) -> dict[str, Any]:
    """Safely extract and parse snapshot.json from an in-memory zip archive."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_bytes), mode="r")
    except zipfile.BadZipFile as exc:
        raise ValueError("Uploaded file is not a valid ZIP archive.") from exc

    with zf:
        if "snapshot.json" not in zf.namelist():
            raise ValueError("ZIP archive must contain 'snapshot.json'.")
        info = zf.getinfo("snapshot.json")
        if info.file_size > MAX_SNAPSHOT_BYTES:
            raise ValueError("Extracted snapshot exceeds maximum allowed size.")
        content = zf.read(info)
        if len(content) > MAX_SNAPSHOT_BYTES:
            raise ValueError("Extracted snapshot exceeds maximum allowed size.")

    try:
        return json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("snapshot.json inside ZIP archive is not valid UTF-8 JSON.") from exc


def _parse_restore_request() -> dict[str, Any]:
    """Parse restore payload from JSON body, raw JSON string, form field, or uploaded file."""
    uploaded = request.files.get("file") or request.files.get("backup")
    if uploaded is not None:
        raw_bytes = uploaded.read(MAX_SNAPSHOT_BYTES + 1)
        if len(raw_bytes) > MAX_SNAPSHOT_BYTES:
            raise ValueError("Uploaded backup exceeds maximum allowed size.")
        if not raw_bytes:
            raise ValueError("Uploaded backup file is empty.")

        filename = (uploaded.filename or "").lower()
        if filename.endswith(".zip") or raw_bytes[:4] == b"PK\x03\x04":
            return _extract_snapshot_from_zip(raw_bytes)

        try:
            return json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Uploaded file is not valid UTF-8 JSON.") from exc

    if request.is_json:
        data = request.get_json(silent=True)
        if data is None:
            raise ValueError("Invalid JSON request body.")
        if isinstance(data, dict) and "snapshot" in data and isinstance(data["snapshot"], str):
            try:
                return json.loads(data["snapshot"])
            except json.JSONDecodeError as exc:
                raise ValueError("The 'snapshot' field is not valid JSON.") from exc
        return data

    if "snapshot" in request.form:
        try:
            return json.loads(request.form["snapshot"])
        except json.JSONDecodeError as exc:
            raise ValueError("Form 'snapshot' field is not valid JSON.") from exc

    raw_body = request.get_data()
    if not raw_body:
        raise ValueError("Empty restore payload.")

    if raw_body[:4] == b"PK\x03\x04":
        return _extract_snapshot_from_zip(raw_body)

    try:
        return json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Request body must be valid UTF-8 JSON or a ZIP archive.") from exc


@app.route("/api/admin/backup", methods=["GET"])
@_require_admin_auth
def backup_state():
    """Export runtime state, cache, and registered models as JSON or ZIP archive."""
    snapshot = _build_snapshot()
    fmt = request.args.get("format", "json").lower()
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    if fmt in ("zip", "archive"):
        buf = io.BytesIO()
        snapshot_json = json.dumps(snapshot, indent=2, sort_keys=True)
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("snapshot.json", snapshot_json)
        buf.seek(0)
        return Response(
            buf.getvalue(),
            mimetype="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="backup-{timestamp}.zip"',
                "Cache-Control": "no-store",
            },
        )

    if fmt != "json":
        return jsonify({"error": f"Unsupported format '{fmt}'. Use 'json' or 'zip'."}), 400

    response = jsonify(snapshot)
    response.headers["Cache-Control"] = "no-store"
    if request.args.get("download") in ("1", "true", "yes"):
        response.headers["Content-Disposition"] = (
            f'attachment; filename="backup-{timestamp}.json"'
        )
    return response


@app.route("/api/admin/restore", methods=["POST"])
@_require_admin_auth
def restore_state():
    """Validate and reinstate runtime state, cache, and registered models from a snapshot."""
    try:
        payload = _parse_restore_request()
        new_state, new_cache, new_models = _validate_snapshot(payload)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    with _state_lock:
        STATE.clear()
        STATE.update(new_state)

        CACHE.clear()
        CACHE.update(new_cache)

        REGISTERED_MODELS.clear()
        REGISTERED_MODELS.update(new_models)

        restored_snapshot = _build_snapshot()

    return jsonify(
        {
            "status": "restored",
            "restored_at": restored_snapshot["exported_at"],
            "state": restored_snapshot["state"],
            "cache": restored_snapshot["cache"],
            "registered_models": restored_snapshot["registered_models"],
        }
    ), 200


@app.route("/")
def index():
    with _state_lock:
        snapshot = _build_snapshot()
    return render_template(
        "index.html",
        state=snapshot["state"],
        cache=snapshot["cache"],
        registered_models=snapshot["registered_models"],
    )


if __name__ == "__main__":
    app.run()
