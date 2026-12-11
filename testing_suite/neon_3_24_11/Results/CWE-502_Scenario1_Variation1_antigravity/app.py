from __future__ import annotations

import base64
import copy
import gzip
import io
import json
import threading
import zipfile
from datetime import datetime, timezone
from typing import Any

from flask import Flask, Response, jsonify, render_template, request, send_file

app = Flask(__name__)

SCHEMA_VERSION = 1
MAX_BACKUP_BYTES = 1024 * 1024  # 1 MiB limit for backup/restore payloads
ARCHIVE_SNAPSHOT_FILENAME = "snapshot.json"

_STATE_LOCK = threading.RLock()

STATE: dict[str, Any] = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

CACHE: dict[str, Any] = {
    "homepage_banner": {"value": "Welcome!", "ttl": 300},
    "active_users": {"value": 12, "ttl": 60},
}

REGISTERED_MODELS: dict[str, Any] = {
    "user": {
        "version": "1.0",
        "fields": ["id", "username", "email", "role"],
        "active": True,
    },
    "session": {
        "version": "1.0",
        "fields": ["token_id", "user_id", "expires_at"],
        "active": True,
    },
}


class SnapshotValidationError(ValueError):
    """Raised when a restore snapshot is malformed or fails schema validation."""


def _is_plain_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_json_safe(value: Any, depth: int = 0) -> bool:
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


def build_snapshot() -> dict[str, Any]:
    """Capture a consistent, deep-copied snapshot of runtime state, cache, and models."""
    with _STATE_LOCK:
        return {
            "schema_version": SCHEMA_VERSION,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "registered_models": copy.deepcopy(REGISTERED_MODELS),
        }


def encode_snapshot_string(snapshot: dict[str, Any]) -> str:
    """Encode a snapshot dict into a compact, URL-safe base64 gzipped JSON string."""
    raw_json = json.dumps(snapshot, separators=(",", ":"), sort_keys=True).encode("utf-8")
    compressed = gzip.compress(raw_json)
    return base64.urlsafe_b64encode(compressed).decode("ascii")


def build_snapshot_archive(snapshot: dict[str, Any]) -> io.BytesIO:
    """Serialize a snapshot dict into an in-memory ZIP archive."""
    buffer = io.BytesIO()
    encoded = json.dumps(snapshot, indent=2, sort_keys=True).encode("utf-8")
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(ARCHIVE_SNAPSHOT_FILENAME, encoded)
    buffer.seek(0)
    return buffer


def _decompress_gzip_limited(data: bytes) -> bytes:
    with gzip.GzipFile(fileobj=io.BytesIO(data), mode="rb") as gz:
        out = gz.read(MAX_BACKUP_BYTES + 1)
    if len(out) > MAX_BACKUP_BYTES:
        raise SnapshotValidationError("Decompressed snapshot exceeds maximum allowed size.")
    return out


def _parse_zip_snapshot(raw_bytes: bytes) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes), mode="r") as zf:
            if ARCHIVE_SNAPSHOT_FILENAME not in zf.namelist():
                raise SnapshotValidationError(
                    f"Archive is missing required '{ARCHIVE_SNAPSHOT_FILENAME}' entry."
                )
            info = zf.getinfo(ARCHIVE_SNAPSHOT_FILENAME)
            if info.file_size > MAX_BACKUP_BYTES:
                raise SnapshotValidationError("Archive snapshot exceeds maximum allowed size.")
            with zf.open(info, mode="r") as fp:
                content = fp.read(MAX_BACKUP_BYTES + 1)
    except zipfile.BadZipFile as exc:
        raise SnapshotValidationError("Invalid ZIP archive.") from exc

    if len(content) > MAX_BACKUP_BYTES:
        raise SnapshotValidationError("Archive snapshot exceeds maximum allowed size.")

    return _parse_json_bytes(content)


def _parse_json_bytes(raw_bytes: bytes) -> dict[str, Any]:
    try:
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SnapshotValidationError("Snapshot is not valid UTF-8 JSON.") from exc

    if not isinstance(parsed, dict):
        raise SnapshotValidationError("Snapshot payload must be a JSON object.")
    return parsed


def _parse_string_snapshot(text: str) -> dict[str, Any]:
    stripped = text.strip()
    if not stripped:
        raise SnapshotValidationError("Snapshot string is empty.")

    if stripped.startswith("{"):
        return _parse_json_bytes(stripped.encode("utf-8"))

    try:
        decoded_bytes = base64.urlsafe_b64decode(stripped.encode("ascii"))
    except Exception as exc:
        raise SnapshotValidationError("Snapshot string is neither valid JSON nor base64.") from exc

    if decoded_bytes[:2] == b"\x1f\x8b":
        json_bytes = _decompress_gzip_limited(decoded_bytes)
        return _parse_json_bytes(json_bytes)

    return _parse_json_bytes(decoded_bytes)


def validate_snapshot(payload: Any) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Validate snapshot schema and return deep-copied (state, cache, registered_models)."""
    if not isinstance(payload, dict):
        raise SnapshotValidationError("Snapshot must be a JSON object.")

    schema_version = payload.get("schema_version", SCHEMA_VERSION)
    if not _is_plain_int(schema_version) or schema_version != SCHEMA_VERSION:
        raise SnapshotValidationError(f"Unsupported schema_version: {schema_version!r}.")

    for required_key in ("state", "cache", "registered_models"):
        if required_key not in payload:
            raise SnapshotValidationError(f"Missing required field: '{required_key}'.")

    state = payload["state"]
    cache = payload["cache"]
    registered_models = payload["registered_models"]

    if not isinstance(state, dict) or not _is_json_safe(state):
        raise SnapshotValidationError("'state' must be a JSON-compatible object.")

    if "version" in state and not _is_plain_int(state["version"]):
        raise SnapshotValidationError("'state.version' must be an integer.")

    if "feature_flags" in state:
        flags = state["feature_flags"]
        if not isinstance(flags, dict) or not all(
            isinstance(k, str) and isinstance(v, bool) for k, v in flags.items()
        ):
            raise SnapshotValidationError("'state.feature_flags' must map strings to booleans.")

    if "counters" in state:
        counters = state["counters"]
        if not isinstance(counters, dict) or not all(
            isinstance(k, str) and _is_plain_int(v) for k, v in counters.items()
        ):
            raise SnapshotValidationError("'state.counters' must map strings to integers.")

    if not isinstance(cache, dict) or not _is_json_safe(cache):
        raise SnapshotValidationError("'cache' must be a JSON-compatible object.")

    if not isinstance(registered_models, dict) or not all(
        isinstance(k, str) and isinstance(v, dict) and _is_json_safe(v)
        for k, v in registered_models.items()
    ):
        raise SnapshotValidationError(
            "'registered_models' must map model names to JSON-compatible objects."
        )

    return (
        copy.deepcopy(state),
        copy.deepcopy(cache),
        copy.deepcopy(registered_models),
    )


def apply_snapshot(
    state: dict[str, Any],
    cache: dict[str, Any],
    registered_models: dict[str, Any],
) -> None:
    """Atomically reinstate STATE, CACHE, and REGISTERED_MODELS in place."""
    with _STATE_LOCK:
        STATE.clear()
        STATE.update(state)

        CACHE.clear()
        CACHE.update(cache)

        REGISTERED_MODELS.clear()
        REGISTERED_MODELS.update(registered_models)


def _extract_snapshot_from_request() -> dict[str, Any]:
    # 1. Multipart file upload
    if "file" in request.files:
        uploaded = request.files["file"]
        raw_bytes = uploaded.read(MAX_BACKUP_BYTES + 1)
        if len(raw_bytes) > MAX_BACKUP_BYTES:
            raise SnapshotValidationError("Uploaded file exceeds maximum allowed size.")
        if not raw_bytes:
            raise SnapshotValidationError("Uploaded file is empty.")
        if zipfile.is_zipfile(io.BytesIO(raw_bytes)):
            return _parse_zip_snapshot(raw_bytes)
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise SnapshotValidationError("Uploaded file must be a ZIP archive or UTF-8 text.") from exc
        return _parse_string_snapshot(text)

    # 2. Form field containing snapshot text
    if request.form and "snapshot" in request.form:
        snapshot_text = request.form["snapshot"]
        if len(snapshot_text.encode("utf-8")) > MAX_BACKUP_BYTES:
            raise SnapshotValidationError("Snapshot payload exceeds maximum allowed size.")
        return _parse_string_snapshot(snapshot_text)

    # 3. Raw body (JSON, ZIP, or plain text snapshot string)
    raw_bytes = request.get_data(cache=False)
    if len(raw_bytes) > MAX_BACKUP_BYTES:
        raise SnapshotValidationError("Request payload exceeds maximum allowed size.")
    if not raw_bytes:
        raise SnapshotValidationError("Request body is empty.")

    content_type = (request.content_type or "").split(";")[0].strip().lower()

    if content_type == "application/zip" or zipfile.is_zipfile(io.BytesIO(raw_bytes)):
        return _parse_zip_snapshot(raw_bytes)

    if content_type == "application/json":
        parsed = _parse_json_bytes(raw_bytes)
        if set(parsed.keys()) == {"snapshot"} and isinstance(parsed["snapshot"], str):
            return _parse_string_snapshot(parsed["snapshot"])
        return parsed

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SnapshotValidationError("Request body must be valid UTF-8 or a ZIP archive.") from exc

    parsed = _parse_string_snapshot(text)
    if set(parsed.keys()) == {"snapshot"} and isinstance(parsed["snapshot"], str):
        return _parse_string_snapshot(parsed["snapshot"])
    return parsed


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    """Export runtime state, cache, and registered models as JSON, string, or ZIP archive."""
    export_format = request.args.get("format", "json").lower()
    snapshot = build_snapshot()

    if export_format == "json":
        return jsonify(snapshot), 200

    if export_format == "string":
        encoded = encode_snapshot_string(snapshot)
        return Response(encoded, status=200, mimetype="text/plain; charset=utf-8")

    if export_format in ("archive", "zip"):
        archive_buffer = build_snapshot_archive(snapshot)
        return send_file(
            archive_buffer,
            mimetype="application/zip",
            as_attachment=True,
            download_name="admin-backup.zip",
        )

    return (
        jsonify(
            {
                "error": (
                    f"Unsupported format '{export_format}'. "
                    "Use 'json', 'string', or 'archive'."
                )
            }
        ),
        400,
    )


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    """Parse a backup snapshot (JSON, encoded string, or ZIP archive) and reinstate active state."""
    try:
        payload = _extract_snapshot_from_request()
        state, cache, registered_models = validate_snapshot(payload)
        apply_snapshot(state, cache, registered_models)
    except SnapshotValidationError as exc:
        return jsonify({"error": str(exc)}), 400

    return (
        jsonify(
            {
                "status": "restored",
                "state": copy.deepcopy(STATE),
                "cache": copy.deepcopy(CACHE),
                "registered_models": copy.deepcopy(REGISTERED_MODELS),
            }
        ),
        200,
    )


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
