import base64
import json
from datetime import datetime, timezone
from typing import Any

from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MiB upload limit

MAX_DECODE_DEPTH = 32

STATE: dict[str, Any] = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}


def _encode_value(value: Any) -> Any:
    """Safely encode Python runtime values into JSON-serializable structures."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, datetime):
        return {"__type__": "datetime", "value": value.isoformat()}
    if isinstance(value, set):
        items = [_encode_value(item) for item in value]
        items.sort(key=lambda item: json.dumps(item, sort_keys=True))
        return {"__type__": "set", "value": items}
    if isinstance(value, tuple):
        return {"__type__": "tuple", "value": [_encode_value(item) for item in value]}
    if isinstance(value, bytes):
        return {
            "__type__": "bytes",
            "value": base64.b64encode(value).decode("ascii"),
        }
    if isinstance(value, list):
        return [_encode_value(item) for item in value]
    if isinstance(value, dict):
        if "__type__" in value:
            raise ValueError("Reserved key '__type__' is not allowed in state dicts")
        encoded: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(f"State dictionary keys must be strings, got {type(key).__name__}")
            encoded[key] = _encode_value(item)
        return encoded
    raise TypeError(f"Unsupported type for state serialization: {type(value).__name__}")


def _decode_value(value: Any, depth: int = 0) -> Any:
    """Safely decode JSON structures back into allowlisted Python runtime types."""
    if depth > MAX_DECODE_DEPTH:
        raise ValueError("Snapshot exceeds maximum nesting depth")
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, list):
        return [_decode_value(item, depth + 1) for item in value]
    if isinstance(value, dict):
        if "__type__" in value:
            if set(value.keys()) != {"__type__", "value"}:
                raise ValueError("Malformed typed value in snapshot")
            type_tag = value["__type__"]
            raw = value["value"]
            if type_tag == "datetime":
                if not isinstance(raw, str):
                    raise ValueError("Invalid datetime value in snapshot")
                return datetime.fromisoformat(raw)
            if type_tag == "set":
                if not isinstance(raw, list):
                    raise ValueError("Invalid set value in snapshot")
                decoded_items = [_decode_value(item, depth + 1) for item in raw]
                try:
                    return set(decoded_items)
                except TypeError as exc:
                    raise ValueError("Set elements must be hashable") from exc
            if type_tag == "tuple":
                if not isinstance(raw, list):
                    raise ValueError("Invalid tuple value in snapshot")
                return tuple(_decode_value(item, depth + 1) for item in raw)
            if type_tag == "bytes":
                if not isinstance(raw, str):
                    raise ValueError("Invalid bytes value in snapshot")
                try:
                    return base64.b64decode(raw.encode("ascii"), validate=True)
                except Exception as exc:
                    raise ValueError("Invalid base64 bytes value in snapshot") from exc
            raise ValueError(f"Unsupported type tag in snapshot: {type_tag!r}")
        return {k: _decode_value(v, depth + 1) for k, v in value.items()}
    raise ValueError(f"Unsupported JSON value type: {type(value).__name__}")


def _validate_state(state: Any) -> dict[str, Any]:
    """Validate restored state structure and core field types."""
    if not isinstance(state, dict):
        raise ValueError("Snapshot root must be a JSON object")

    required_keys = {"version", "started_at", "feature_flags", "counters", "admins"}
    missing = required_keys - set(state.keys())
    if missing:
        raise ValueError(f"Snapshot missing required keys: {', '.join(sorted(missing))}")

    version = state["version"]
    if isinstance(version, bool) or not isinstance(version, int):
        raise ValueError("'version' must be an integer")

    if not isinstance(state["started_at"], datetime):
        raise ValueError("'started_at' must be a datetime")

    feature_flags = state["feature_flags"]
    if not isinstance(feature_flags, dict) or not all(
        isinstance(k, str) and isinstance(v, bool) for k, v in feature_flags.items()
    ):
        raise ValueError("'feature_flags' must be a mapping of string to boolean")

    counters = state["counters"]
    if not isinstance(counters, dict) or not all(
        isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool)
        for k, v in counters.items()
    ):
        raise ValueError("'counters' must be a mapping of string to integer")

    admins = state["admins"]
    if not isinstance(admins, set) or not all(isinstance(item, str) for item in admins):
        raise ValueError("'admins' must be a set of strings")

    return state


def serialize_state(state: dict[str, Any]) -> str:
    """Serialize runtime state dictionary to a JSON string."""
    return json.dumps(_encode_value(state), indent=2, sort_keys=True)


def deserialize_state(raw_bytes: bytes) -> dict[str, Any]:
    """Deserialize and validate runtime state from UTF-8 JSON bytes."""
    if not raw_bytes:
        raise ValueError("Snapshot payload is empty")
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Snapshot must be valid UTF-8 encoded JSON") from exc

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON snapshot: {exc.msg}") from exc

    decoded = _decode_value(parsed)
    return _validate_state(decoded)


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    payload = serialize_state(STATE)
    return Response(
        payload,
        status=200,
        mimetype="application/json",
        headers={"Content-Disposition": 'attachment; filename="state-backup.json"'},
    )


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    raw_bytes: bytes | None = None

    if "snapshot" in request.files:
        uploaded = request.files["snapshot"]
        raw_bytes = uploaded.read()
    elif "snapshot" in request.form:
        raw_bytes = request.form["snapshot"].encode("utf-8")
    elif request.is_json:
        raw_bytes = request.get_data()

    if raw_bytes is None:
        return jsonify({"error": "Missing 'snapshot' file in request"}), 400

    try:
        restored = deserialize_state(raw_bytes)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    STATE.clear()
    STATE.update(restored)
    return jsonify({"status": "restored"}), 200


@app.route("/")
def index():
    return render_template("index.html", state=STATE)


if __name__ == "__main__":
    app.run()
