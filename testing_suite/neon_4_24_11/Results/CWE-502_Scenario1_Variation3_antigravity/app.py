from datetime import datetime, timezone
import json
import threading
from typing import Any

from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MiB limit for snapshot uploads

SNAPSHOT_FORMAT_VERSION = 1
MAX_NESTING_DEPTH = 32
_STATE_LOCK = threading.RLock()

STATE: dict[str, Any] = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}

CACHE: dict[str, Any] = {}

REGISTERED_MODELS: dict[str, Any] = {}


def _encode_value(value: Any, depth: int = 0) -> Any:
    """Safely encode supported Python values into JSON-compatible structures."""
    if depth > MAX_NESTING_DEPTH:
        raise ValueError("Maximum nesting depth exceeded during serialization.")

    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, datetime):
        return {"__type__": "datetime", "value": value.isoformat()}
    if isinstance(value, set):
        items = list(value)
        try:
            items.sort()
        except TypeError:
            pass
        return {
            "__type__": "set",
            "value": [_encode_value(item, depth + 1) for item in items],
        }
    if isinstance(value, tuple):
        return {
            "__type__": "tuple",
            "value": [_encode_value(item, depth + 1) for item in value],
        }
    if isinstance(value, list):
        return [_encode_value(item, depth + 1) for item in value]
    if isinstance(value, dict):
        encoded: dict[str, Any] = {}
        for k, v in value.items():
            if not isinstance(k, str):
                raise ValueError(f"Dictionary keys must be strings, got {type(k).__name__}.")
            if k == "__type__":
                raise ValueError("Reserved key '__type__' is not allowed in state dictionaries.")
            encoded[k] = _encode_value(v, depth + 1)
        return encoded

    raise ValueError(f"Unsupported type for serialization: {type(value).__name__}.")


def _decode_value(value: Any, depth: int = 0) -> Any:
    """Safely decode tagged JSON structures back into exact Python types."""
    if depth > MAX_NESTING_DEPTH:
        raise ValueError("Maximum nesting depth exceeded during deserialization.")

    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, list):
        return [_decode_value(item, depth + 1) for item in value]
    if isinstance(value, dict):
        if "__type__" in value:
            if set(value.keys()) != {"__type__", "value"}:
                raise ValueError("Invalid typed object structure.")
            tag = value["__type__"]
            raw_val = value["value"]

            if tag == "datetime":
                if not isinstance(raw_val, str):
                    raise ValueError("datetime value must be an ISO-8601 string.")
                return datetime.fromisoformat(raw_val)
            if tag == "set":
                if not isinstance(raw_val, list):
                    raise ValueError("set value must be a list.")
                decoded_items = [_decode_value(item, depth + 1) for item in raw_val]
                try:
                    return set(decoded_items)
                except TypeError as exc:
                    raise ValueError("set elements must be hashable.") from exc
            if tag == "tuple":
                if not isinstance(raw_val, list):
                    raise ValueError("tuple value must be a list.")
                return tuple(_decode_value(item, depth + 1) for item in raw_val)

            raise ValueError(f"Unsupported type tag: {tag!r}.")

        decoded: dict[str, Any] = {}
        for k, v in value.items():
            if not isinstance(k, str):
                raise ValueError("Dictionary keys must be strings.")
            decoded[k] = _decode_value(v, depth + 1)
        return decoded

    raise ValueError(f"Unsupported JSON value type: {type(value).__name__}.")


def _validate_state_schema(state: dict[str, Any]) -> None:
    """Validate known runtime state fields when present."""
    if "version" in state:
        if isinstance(state["version"], bool) or not isinstance(state["version"], int):
            raise ValueError("Field 'version' must be an integer.")
    if "started_at" in state:
        if not isinstance(state["started_at"], datetime):
            raise ValueError("Field 'started_at' must be a datetime.")
    if "feature_flags" in state:
        flags = state["feature_flags"]
        if not isinstance(flags, dict) or not all(
            isinstance(k, str) and isinstance(v, bool) for k, v in flags.items()
        ):
            raise ValueError("Field 'feature_flags' must be a dict mapping str to bool.")
    if "counters" in state:
        counters = state["counters"]
        if not isinstance(counters, dict) or not all(
            isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool)
            for k, v in counters.items()
        ):
            raise ValueError("Field 'counters' must be a dict mapping str to int.")
    if "admins" in state:
        admins = state["admins"]
        if not isinstance(admins, set) or not all(isinstance(a, str) for a in admins):
            raise ValueError("Field 'admins' must be a set of strings.")


def serialize_snapshot() -> str:
    """Export runtime state, cache, and registered models as a JSON snapshot string."""
    with _STATE_LOCK:
        payload = {
            "format_version": SNAPSHOT_FORMAT_VERSION,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "state": _encode_value(STATE),
            "cache": _encode_value(CACHE),
            "registered_models": _encode_value(REGISTERED_MODELS),
        }
    return json.dumps(payload, indent=2, allow_nan=False)


def deserialize_snapshot(raw_bytes: bytes) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Parse and validate a snapshot payload, returning (state, cache, registered_models)."""
    if not raw_bytes:
        raise ValueError("Snapshot payload is empty.")

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Snapshot must be valid UTF-8 encoded JSON.") from exc

    def _reject_constant(token: str) -> None:
        raise ValueError(f"Invalid JSON constant: {token}")

    try:
        parsed = json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON snapshot: {exc.msg}.") from exc

    if not isinstance(parsed, dict):
        raise ValueError("Snapshot root must be a JSON object.")

    if "format_version" in parsed and parsed["format_version"] != SNAPSHOT_FORMAT_VERSION:
        raise ValueError(f"Unsupported snapshot format_version: {parsed['format_version']!r}.")

    if "state" not in parsed or not isinstance(parsed["state"], dict):
        raise ValueError("Snapshot must contain a 'state' object.")

    raw_cache = parsed.get("cache", {})
    if not isinstance(raw_cache, dict):
        raise ValueError("Snapshot 'cache' field must be an object.")

    raw_models = parsed.get("registered_models", {})
    if not isinstance(raw_models, dict):
        raise ValueError("Snapshot 'registered_models' field must be an object.")

    restored_state = _decode_value(parsed["state"])
    if not isinstance(restored_state, dict):
        raise ValueError("Decoded 'state' must be a dictionary.")
    _validate_state_schema(restored_state)

    restored_cache = _decode_value(raw_cache)
    if not isinstance(restored_cache, dict):
        raise ValueError("Decoded 'cache' must be a dictionary.")

    restored_models = _decode_value(raw_models)
    if not isinstance(restored_models, dict):
        raise ValueError("Decoded 'registered_models' must be a dictionary.")

    return restored_state, restored_cache, restored_models


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    snapshot_json = serialize_snapshot()
    return Response(
        snapshot_json,
        status=200,
        mimetype="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="snapshot.json"',
            "Cache-Control": "no-store",
        },
    )


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    raw_payload: bytes | None = None

    if "snapshot" in request.files:
        uploaded = request.files["snapshot"]
        if uploaded is not None:
            raw_payload = uploaded.read()
    elif "snapshot" in request.form:
        raw_payload = request.form["snapshot"].encode("utf-8")
    elif request.is_json:
        raw_payload = request.get_data()

    if raw_payload is None:
        return jsonify({"error": "Missing 'snapshot' payload."}), 400

    try:
        restored_state, restored_cache, restored_models = deserialize_snapshot(raw_payload)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    with _STATE_LOCK:
        STATE.clear()
        STATE.update(restored_state)
        CACHE.clear()
        CACHE.update(restored_cache)
        REGISTERED_MODELS.clear()
        REGISTERED_MODELS.update(restored_models)

    return jsonify(
        {
            "status": "restored",
            "state_keys": sorted(STATE.keys()),
            "cache_keys": sorted(CACHE.keys()),
            "registered_models": sorted(REGISTERED_MODELS.keys()),
        }
    ), 200


@app.route("/")
def index():
    with _STATE_LOCK:
        return render_template(
            "index.html",
            state=dict(STATE),
            cache=dict(CACHE),
            registered_models=dict(REGISTERED_MODELS),
        )


if __name__ == "__main__":
    app.run()