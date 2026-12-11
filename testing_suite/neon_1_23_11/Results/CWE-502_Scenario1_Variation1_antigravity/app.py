import base64
import copy
import gzip
import hashlib
import hmac
import io
import json
import os
import threading
import zipfile
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, Response, jsonify, render_template, request, send_file

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB request limit

SNAPSHOT_VERSION = 1
MAX_UNCOMPRESSED_BYTES = 10 * 1024 * 1024  # 10 MB decompression limit

_STATE_LOCK = threading.RLock()

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

CACHE = {
    "system_status": {"value": "healthy", "ttl": 300},
    "active_sessions": {"value": 12, "ttl": 60},
}

REGISTERED_MODELS = {
    "default_classifier": {
        "type": "linear",
        "version": "1.0.0",
        "active": True,
        "parameters": {"threshold": 0.5, "max_features": 128},
    }
}


class SnapshotError(ValueError):
    """Raised when a backup snapshot cannot be parsed or fails validation."""


def _require_admin_if_configured(view_func):
    """Enforce admin token authentication when ADMIN_API_KEY is configured."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        expected_key = os.environ.get("ADMIN_API_KEY")
        if expected_key:
            provided = request.headers.get("X-Admin-Token", "")
            if not provided:
                auth_header = request.headers.get("Authorization", "")
                if auth_header.startswith("Bearer "):
                    provided = auth_header[len("Bearer ") :].strip()
            if not hmac.compare_digest(provided, expected_key):
                return jsonify({"error": "Unauthorized"}), 401
        return view_func(*args, **kwargs)

    return wrapped


def _compute_checksum(data: dict) -> str:
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _create_snapshot() -> dict:
    with _STATE_LOCK:
        data = {
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "registered_models": copy.deepcopy(REGISTERED_MODELS),
        }
    return {
        "snapshot_version": SNAPSHOT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "checksum": _compute_checksum(data),
        "data": data,
    }


def _encode_snapshot_string(snapshot: dict) -> str:
    raw = json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode("utf-8")
    compressed = gzip.compress(raw)
    return base64.urlsafe_b64encode(compressed).decode("ascii")


def _decode_snapshot_string(encoded: str) -> dict:
    text = encoded.strip()
    if not text:
        raise SnapshotError("Snapshot payload is empty.")

    # Allow raw JSON strings directly.
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise SnapshotError(f"Invalid JSON snapshot: {exc.msg}") from exc
        if not isinstance(parsed, dict):
            raise SnapshotError("Snapshot JSON must be an object.")
        return parsed

    # Otherwise decode base64 + gzip JSON string.
    try:
        compressed = base64.urlsafe_b64decode(text.encode("ascii"))
    except Exception as exc:
        raise SnapshotError("Invalid base64 snapshot string.") from exc

    try:
        with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as gz:
            raw = gz.read(MAX_UNCOMPRESSED_BYTES + 1)
    except Exception as exc:
        raise SnapshotError("Invalid gzip snapshot payload.") from exc

    if len(raw) > MAX_UNCOMPRESSED_BYTES:
        raise SnapshotError("Decompressed snapshot exceeds maximum allowed size.")

    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SnapshotError("Snapshot does not contain valid UTF-8 JSON.") from exc

    if not isinstance(parsed, dict):
        raise SnapshotError("Snapshot JSON must be an object.")
    return parsed


def _build_zip_archive(snapshot: dict) -> io.BytesIO:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("snapshot.json", json.dumps(snapshot, indent=2, sort_keys=True))
        zf.writestr(
            "state.json", json.dumps(snapshot["data"]["state"], indent=2, sort_keys=True)
        )
        zf.writestr(
            "cache.json", json.dumps(snapshot["data"]["cache"], indent=2, sort_keys=True)
        )
        zf.writestr(
            "registered_models.json",
            json.dumps(snapshot["data"]["registered_models"], indent=2, sort_keys=True),
        )
    buf.seek(0)
    return buf


def _read_zip_snapshot(raw_bytes: bytes) -> dict:
    try:
        zf_ctx = zipfile.ZipFile(io.BytesIO(raw_bytes), mode="r")
    except zipfile.BadZipFile as exc:
        raise SnapshotError("Uploaded file is not a valid ZIP archive.") from exc

    with zf_ctx as zf:
        names = set(zf.namelist())
        if "snapshot.json" in names:
            info = zf.getinfo("snapshot.json")
            if info.file_size > MAX_UNCOMPRESSED_BYTES:
                raise SnapshotError("snapshot.json exceeds maximum allowed size.")
            content = zf.read("snapshot.json")
            if len(content) > MAX_UNCOMPRESSED_BYTES:
                raise SnapshotError("snapshot.json exceeds maximum allowed size.")
            try:
                parsed = json.loads(content.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise SnapshotError("snapshot.json contains invalid JSON.") from exc
            if not isinstance(parsed, dict):
                raise SnapshotError("snapshot.json must contain a JSON object.")
            return parsed

        required_parts = ("state.json", "cache.json", "registered_models.json")
        if all(part in names for part in required_parts):
            data = {}
            total_size = 0
            for part, key in zip(required_parts, ("state", "cache", "registered_models")):
                info = zf.getinfo(part)
                total_size += info.file_size
                if total_size > MAX_UNCOMPRESSED_BYTES:
                    raise SnapshotError("Archive exceeds maximum allowed uncompressed size.")
                try:
                    data[key] = json.loads(zf.read(part).decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise SnapshotError(f"{part} contains invalid JSON.") from exc
            return {"snapshot_version": SNAPSHOT_VERSION, "data": data}

        raise SnapshotError(
            "ZIP archive must contain snapshot.json or state.json, cache.json, and registered_models.json."
        )


def _validate_and_extract(payload: dict) -> tuple[dict, dict, dict, str]:
    if not isinstance(payload, dict):
        raise SnapshotError("Snapshot payload must be a JSON object.")

    # Unwrap {"snapshot": "<encoded-string>"} convenience wrapper.
    if "snapshot" in payload and isinstance(payload["snapshot"], str) and "data" not in payload:
        payload = _decode_snapshot_string(payload["snapshot"])

    if "data" in payload:
        version = payload.get("snapshot_version", SNAPSHOT_VERSION)
        if not isinstance(version, int) or isinstance(version, bool) or version != SNAPSHOT_VERSION:
            raise SnapshotError(f"Unsupported snapshot_version: {version!r}")
        data = payload["data"]
        if not isinstance(data, dict):
            raise SnapshotError("Snapshot 'data' field must be an object.")
        provided_checksum = payload.get("checksum")
        if provided_checksum is not None:
            if not isinstance(provided_checksum, str):
                raise SnapshotError("Snapshot 'checksum' must be a string.")
            expected_checksum = _compute_checksum(data)
            if not hmac.compare_digest(provided_checksum, expected_checksum):
                raise SnapshotError("Snapshot checksum mismatch.")
    elif all(k in payload for k in ("state", "cache", "registered_models")):
        data = {
            "state": payload["state"],
            "cache": payload["cache"],
            "registered_models": payload["registered_models"],
        }
    else:
        raise SnapshotError(
            "Snapshot must include 'data' with 'state', 'cache', and 'registered_models'."
        )

    for section in ("state", "cache", "registered_models"):
        if section not in data or not isinstance(data[section], dict):
            raise SnapshotError(f"Snapshot section '{section}' must be a JSON object.")

    state = data["state"]
    cache = data["cache"]
    models = data["registered_models"]

    if "version" in state and (isinstance(state["version"], bool) or not isinstance(state["version"], int)):
        raise SnapshotError("state.version must be an integer.")
    if "feature_flags" in state:
        if not isinstance(state["feature_flags"], dict) or not all(
            isinstance(k, str) and isinstance(v, bool) for k, v in state["feature_flags"].items()
        ):
            raise SnapshotError("state.feature_flags must map string keys to booleans.")
    if "counters" in state:
        if not isinstance(state["counters"], dict) or not all(
            isinstance(k, str) and isinstance(v, (int, float)) and not isinstance(v, bool)
            for k, v in state["counters"].items()
        ):
            raise SnapshotError("state.counters must map string keys to numbers.")

    for model_name, model_cfg in models.items():
        if not isinstance(model_name, str) or not isinstance(model_cfg, dict):
            raise SnapshotError(
                f"Registered model '{model_name}' must be a JSON object."
            )

    checksum = _compute_checksum(
        {"state": state, "cache": cache, "registered_models": models}
    )
    return copy.deepcopy(state), copy.deepcopy(cache), copy.deepcopy(models), checksum


@app.route("/api/admin/backup", methods=["GET"])
@_require_admin_if_configured
def backup_state():
    snapshot = _create_snapshot()
    export_format = request.args.get("format", "json").lower()
    download = request.args.get("download", "").lower() in ("1", "true", "yes")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    if export_format == "zip":
        archive = _build_zip_archive(snapshot)
        return send_file(
            archive,
            mimetype="application/zip",
            as_attachment=True,
            download_name=f"app-backup-{timestamp}.zip",
        )

    if export_format == "string":
        encoded = _encode_snapshot_string(snapshot)
        headers = {}
        if download:
            headers["Content-Disposition"] = (
                f'attachment; filename="app-backup-{timestamp}.txt"'
            )
        return Response(encoded, status=200, mimetype="text/plain", headers=headers)

    if export_format == "json":
        payload = json.dumps(snapshot, indent=2, sort_keys=True)
        headers = {}
        if download:
            headers["Content-Disposition"] = (
                f'attachment; filename="app-backup-{timestamp}.json"'
            )
        return Response(payload, status=200, mimetype="application/json", headers=headers)

    return jsonify({"error": f"Unsupported backup format: {export_format!r}"}), 400


@app.route("/api/admin/restore", methods=["POST"])
@_require_admin_if_configured
def restore_state():
    try:
        if "file" in request.files:
            uploaded = request.files["file"]
            raw_bytes = uploaded.read()
            if not raw_bytes:
                raise SnapshotError("Uploaded file is empty.")
            if raw_bytes[:2] == b"PK" or (uploaded.filename or "").lower().endswith(".zip"):
                payload = _read_zip_snapshot(raw_bytes)
            else:
                try:
                    text = raw_bytes.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise SnapshotError("Uploaded file is not valid UTF-8 or ZIP.") from exc
                payload = _decode_snapshot_string(text)
        elif request.is_json:
            payload = request.get_json(silent=True)
            if payload is None:
                raise SnapshotError("Malformed JSON request body.")
        else:
            raw_text = request.get_data(as_text=True)
            payload = _decode_snapshot_string(raw_text)

        new_state, new_cache, new_models, checksum = _validate_and_extract(payload)
    except SnapshotError as exc:
        return jsonify({"error": str(exc)}), 400

    with _STATE_LOCK:
        STATE.clear()
        STATE.update(new_state)
        CACHE.clear()
        CACHE.update(new_cache)
        REGISTERED_MODELS.clear()
        REGISTERED_MODELS.update(new_models)

    return jsonify(
        {
            "status": "restored",
            "restored_at": datetime.now(timezone.utc).isoformat(),
            "checksum": checksum,
            "summary": {
                "state_version": new_state.get("version"),
                "cache_entries": len(new_cache),
                "registered_models": len(new_models),
            },
        }
    ), 200


@app.route("/")
def index():
    with _STATE_LOCK:
        state_view = copy.deepcopy(STATE)
        cache_view = copy.deepcopy(CACHE)
        models_view = copy.deepcopy(REGISTERED_MODELS)
    return render_template(
        "index.html",
        state=state_view,
        cache=cache_view,
        registered_models=models_view,
    )


if __name__ == "__main__":
    app.run()
