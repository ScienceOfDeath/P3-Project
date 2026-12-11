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
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MB upload limit

MAX_SNAPSHOT_BYTES = 1 * 1024 * 1024  # 1 MB uncompressed snapshot limit
SNAPSHOT_SCHEMA_VERSION = 1

STATE_LOCK = threading.Lock()

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

CACHE = {
    "homepage_banner": "System operational",
    "last_sync": "2026-01-01T00:00:00Z",
}

REGISTERED_MODELS = {
    "User": {"fields": ["id", "username", "role"], "version": 1},
    "Session": {"fields": ["token", "user_id", "expires_at"], "version": 1},
}


def require_admin_auth(fn):
    """Enforce X-Admin-Key header when ADMIN_API_KEY env var is configured."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        expected_key = os.environ.get("ADMIN_API_KEY")
        if expected_key:
            provided_key = request.headers.get("X-Admin-Key", "")
            if not provided_key or not hmac.compare_digest(provided_key, expected_key):
                return jsonify({"status": "error", "error": "Unauthorized"}), 401
        return fn(*args, **kwargs)
    return wrapper


def _is_strict_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def build_snapshot() -> dict:
    """Create a deep-copied, JSON-serializable snapshot of active runtime state."""
    with STATE_LOCK:
        return {
            "schema_version": SNAPSHOT_SCHEMA_VERSION,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "registered_models": copy.deepcopy(REGISTERED_MODELS),
        }


def validate_snapshot(payload) -> tuple[dict | None, str | None]:
    """Validate a snapshot dict and return (normalized_snapshot, error_message)."""
    if not isinstance(payload, dict):
        return None, "Snapshot must be a JSON object."

    schema_version = payload.get("schema_version", SNAPSHOT_SCHEMA_VERSION)
    if not _is_strict_int(schema_version) or schema_version != SNAPSHOT_SCHEMA_VERSION:
        return None, f"Unsupported schema_version: {schema_version!r}."

    for section in ("state", "cache", "registered_models"):
        if section not in payload:
            return None, f"Missing required section: '{section}'."
        if not isinstance(payload[section], dict):
            return None, f"Section '{section}' must be a JSON object."

    state = payload["state"]
    if "version" in state and (not _is_strict_int(state["version"]) or state["version"] < 0):
        return None, "'state.version' must be a non-negative integer."

    if "feature_flags" in state:
        flags = state["feature_flags"]
        if not isinstance(flags, dict) or not all(
            isinstance(k, str) and isinstance(v, bool) for k, v in flags.items()
        ):
            return None, "'state.feature_flags' must be an object mapping strings to booleans."

    if "counters" in state:
        counters = state["counters"]
        if not isinstance(counters, dict) or not all(
            isinstance(k, str) and _is_strict_int(v) for k, v in counters.items()
        ):
            return None, "'state.counters' must be an object mapping strings to integers."

    cache = payload["cache"]
    if not all(isinstance(k, str) for k in cache):
        return None, "'cache' keys must be strings."

    registered_models = payload["registered_models"]
    if not all(
        isinstance(k, str) and isinstance(v, dict) for k, v in registered_models.items()
    ):
        return None, "'registered_models' must map model names to definition objects."

    return {
        "state": copy.deepcopy(state),
        "cache": copy.deepcopy(cache),
        "registered_models": copy.deepcopy(registered_models),
    }, None


def _parse_zip_snapshot(raw_bytes: bytes) -> tuple[dict | None, str | None]:
    """Safely read snapshot.json from an in-memory ZIP archive without touching disk."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes), mode="r") as zf:
            if "snapshot.json" not in zf.namelist():
                return None, "Archive does not contain 'snapshot.json'."
            info = zf.getinfo("snapshot.json")
            if info.file_size > MAX_SNAPSHOT_BYTES:
                return None, "Snapshot inside archive exceeds maximum allowed size."
            with zf.open(info, mode="r") as member:
                content = member.read(MAX_SNAPSHOT_BYTES + 1)
            if len(content) > MAX_SNAPSHOT_BYTES:
                return None, "Snapshot inside archive exceeds maximum allowed size."
    except zipfile.BadZipFile:
        return None, "Invalid ZIP archive."

    try:
        return json.loads(content.decode("utf-8")), None
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"Invalid JSON in archive snapshot: {exc}"


def _extract_snapshot_payload() -> tuple[dict | None, str | None]:
    """Extract snapshot payload from JSON body, raw JSON string, form field, or file upload."""
    if "file" in request.files:
        uploaded = request.files["file"]
        raw_bytes = uploaded.read(MAX_SNAPSHOT_BYTES + 1)
        if len(raw_bytes) > MAX_SNAPSHOT_BYTES:
            return None, "Uploaded file exceeds maximum allowed size."
        if not raw_bytes:
            return None, "Uploaded file is empty."
        if raw_bytes[:2] == b"PK" or (uploaded.filename or "").lower().endswith(".zip"):
            return _parse_zip_snapshot(raw_bytes)
        try:
            return json.loads(raw_bytes.decode("utf-8")), None
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return None, f"Invalid JSON file: {exc}"

    if "snapshot" in request.form:
        raw_text = request.form["snapshot"].strip()
        if not raw_text:
            return None, "Snapshot field is empty."
        try:
            return json.loads(raw_text), None
        except json.JSONDecodeError as exc:
            return None, f"Invalid JSON in snapshot form field: {exc}"

    content_type = (request.content_type or "").lower()
    if "application/zip" in content_type:
        raw_bytes = request.get_data()
        if len(raw_bytes) > MAX_SNAPSHOT_BYTES:
            return None, "Archive payload exceeds maximum allowed size."
        return _parse_zip_snapshot(raw_bytes)

    raw_bytes = request.get_data()
    if not raw_bytes:
        return None, "Request body is empty."
    if len(raw_bytes) > MAX_SNAPSHOT_BYTES:
        return None, "Request payload exceeds maximum allowed size."

    if raw_bytes[:2] == b"PK":
        return _parse_zip_snapshot(raw_bytes)

    try:
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"Invalid JSON payload: {exc}"

    # Support wrapper object {"snapshot": {...}} or {"snapshot": "<json string>"}
    if isinstance(parsed, dict) and "snapshot" in parsed and "state" not in parsed:
        inner = parsed["snapshot"]
        if isinstance(inner, str):
            try:
                parsed = json.loads(inner)
            except json.JSONDecodeError as exc:
                return None, f"Invalid JSON string in 'snapshot' field: {exc}"
        elif isinstance(inner, dict):
            parsed = inner
        else:
            return None, "'snapshot' field must be a JSON object or JSON string."

    return parsed, None


@app.route("/api/admin/backup", methods=["GET"])
@require_admin_auth
def backup_state():
    snapshot = build_snapshot()
    snapshot_json = json.dumps(snapshot, indent=2, sort_keys=True)
    export_format = request.args.get("format", "json").lower()
    download = request.args.get("download", "").lower() in ("1", "true", "yes")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    if export_format in ("zip", "archive"):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("snapshot.json", snapshot_json.encode("utf-8"))
        buffer.seek(0)
        return Response(
            buffer.getvalue(),
            mimetype="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="app-backup-{timestamp}.zip"'
            },
        )

    if download:
        return Response(
            snapshot_json,
            mimetype="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="app-backup-{timestamp}.json"'
            },
        )

    return Response(snapshot_json, mimetype="application/json")


@app.route("/api/admin/restore", methods=["POST"])
@require_admin_auth
def restore_state():
    raw_payload, parse_error = _extract_snapshot_payload()
    if parse_error:
        return jsonify({"status": "error", "error": parse_error}), 400

    normalized, validation_error = validate_snapshot(raw_payload)
    if validation_error:
        return jsonify({"status": "error", "error": validation_error}), 400

    with STATE_LOCK:
        STATE.clear()
        STATE.update(normalized["state"])

        CACHE.clear()
        CACHE.update(normalized["cache"])

        REGISTERED_MODELS.clear()
        REGISTERED_MODELS.update(normalized["registered_models"])

        restored_view = {
            "status": "restored",
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "registered_models": copy.deepcopy(REGISTERED_MODELS),
        }

    return jsonify(restored_view), 200


@app.route("/")
def index():
    with STATE_LOCK:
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
    with STATE_LOCK:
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
