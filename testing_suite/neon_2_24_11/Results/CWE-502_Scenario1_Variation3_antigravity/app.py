import base64
import json
from datetime import date, datetime, timezone
from typing import Any

from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MiB upload limit

SNAPSHOT_FORMAT_VERSION = 1
MAX_NESTING_DEPTH = 32
TYPE_KEY = "__type__"
VALUE_KEY = "value"

STATE: dict[str, Any] = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}

CACHE: dict[str, Any] = {}

REGISTERED_MODELS: dict[str, dict[str, Any]] = {}


def _encode_value(obj: Any, depth: int = 0) -> Any:
    """Safely encode Python runtime values into JSON-compatible structures."""
    if depth > MAX_NESTING_DEPTH:
        raise ValueError("Maximum nesting depth exceeded during serialization")

    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, datetime):
        return {TYPE_KEY: "datetime", VALUE_KEY: obj.isoformat()}
    if isinstance(obj, date):
        return {TYPE_KEY: "date", VALUE_KEY: obj.isoformat()}
    if isinstance(obj, bytes):
        return {TYPE_KEY: "bytes", VALUE_KEY: base64.b64encode(obj).decode("ascii")}
    if isinstance(obj, set):
        items = [_encode_value(item, depth + 1) for item in obj]
        try:
            items.sort(key=lambda x: json.dumps(x, sort_keys=True))
        except TypeError:
            pass
        return {TYPE_KEY: "set", VALUE_KEY: items}
    if isinstance(obj, frozenset):
        items = [_encode_value(item, depth + 1) for item in obj]
        try:
            items.sort(key=lambda x: json.dumps(x, sort_keys=True))
        except TypeError:
            pass
        return {TYPE_KEY: "frozenset", VALUE_KEY: items}
    if isinstance(obj, tuple):
        return {TYPE_KEY: "tuple", VALUE_KEY: [_encode_value(item, depth + 1) for item in obj]}
    if isinstance(obj, list):
        return [_encode_value(item, depth + 1) for item in obj]
    if isinstance(obj, dict):
        encoded_items: dict[str, Any] = {}
        for k, v in obj.items():
            if not isinstance(k, str):
                raise TypeError(f"Unsupported dict key type: {type(k).__name__}")
            encoded_items[k] = _encode_value(v, depth + 1)
        if TYPE_KEY in encoded_items:
            return {TYPE_KEY: "dict", VALUE_KEY: encoded_items}
        return encoded_items

    raise TypeError(f"Unsupported type for snapshot serialization: {type(obj).__name__}")


def _decode_value(obj: Any, depth: int = 0) -> Any:
    """Safely decode JSON structures back into allowlisted Python runtime types."""
    if depth > MAX_NESTING_DEPTH:
        raise ValueError("Maximum nesting depth exceeded during deserialization")

    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, list):
        return [_decode_value(item, depth + 1) for item in obj]
    if isinstance(obj, dict):
        if TYPE_KEY in obj:
            if set(obj.keys()) != {TYPE_KEY, VALUE_KEY}:
                raise ValueError("Malformed typed value in snapshot")
            type_name = obj[TYPE_KEY]
            raw_value = obj[VALUE_KEY]

            if type_name == "datetime":
                if not isinstance(raw_value, str):
                    raise ValueError("datetime value must be an ISO-8601 string")
                return datetime.fromisoformat(raw_value)
            if type_name == "date":
                if not isinstance(raw_value, str):
                    raise ValueError("date value must be an ISO-8601 string")
                return date.fromisoformat(raw_value)
            if type_name == "bytes":
                if not isinstance(raw_value, str):
                    raise ValueError("bytes value must be a base64 string")
                return base64.b64decode(raw_value.encode("ascii"), validate=True)
            if type_name == "set":
                if not isinstance(raw_value, list):
                    raise ValueError("set value must be a list")
                return {_decode_value(item, depth + 1) for item in raw_value}
            if type_name == "frozenset":
                if not isinstance(raw_value, list):
                    raise ValueError("frozenset value must be a list")
                return frozenset(_decode_value(item, depth + 1) for item in raw_value)
            if type_name == "tuple":
                if not isinstance(raw_value, list):
                    raise ValueError("tuple value must be a list")
                return tuple(_decode_value(item, depth + 1) for item in raw_value)
            if type_name == "dict":
                if not isinstance(raw_value, dict):
                    raise ValueError("dict value must be a JSON object")
                return {k: _decode_value(v, depth + 1) for k, v in raw_value.items()}

            raise ValueError(f"Unsupported type tag in snapshot: {type_name!r}")

        return {k: _decode_value(v, depth + 1) for k, v in obj.items()}

    raise ValueError(f"Unexpected JSON value type: {type(obj).__name__}")


def _validate_state(state: Any) -> dict[str, Any]:
    if not isinstance(state, dict):
        raise ValueError("Snapshot 'state' must be a JSON object")

    if "version" in state and (isinstance(state["version"], bool) or not isinstance(state["version"], int)):
        raise ValueError("state.version must be an integer")
    if "started_at" in state and not isinstance(state["started_at"], datetime):
        raise ValueError("state.started_at must be a datetime")
    if "feature_flags" in state:
        flags = state["feature_flags"]
        if not isinstance(flags, dict) or not all(
            isinstance(k, str) and isinstance(v, bool) for k, v in flags.items()
        ):
            raise ValueError("state.feature_flags must be a mapping of string to boolean")
    if "counters" in state:
        counters = state["counters"]
        if not isinstance(counters, dict) or not all(
            isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool)
            for k, v in counters.items()
        ):
            raise ValueError("state.counters must be a mapping of string to integer")
    if "admins" in state:
        admins = state["admins"]
        if not isinstance(admins, set) or not all(isinstance(a, str) for a in admins):
            raise ValueError("state.admins must be a set of strings")

    return state


def export_snapshot() -> str:
    payload = {
        "format_version": SNAPSHOT_FORMAT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "state": _encode_value(STATE),
        "cache": _encode_value(CACHE),
        "registered_models": _encode_value(REGISTERED_MODELS),
    }
    return json.dumps(payload, indent=2, sort_keys=True)


def parse_snapshot(raw_bytes: bytes) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Snapshot must be valid UTF-8") from exc

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("Snapshot must be valid JSON") from exc

    if not isinstance(data, dict):
        raise ValueError("Snapshot root must be a JSON object")

    format_version = data.get("format_version")
    if format_version is not None and format_version != SNAPSHOT_FORMAT_VERSION:
        raise ValueError(f"Unsupported snapshot format_version: {format_version!r}")

    if "state" not in data:
        raise ValueError("Snapshot is missing required 'state' section")

    restored_state = _validate_state(_decode_value(data["state"]))

    restored_cache = _decode_value(data.get("cache", {}))
    if not isinstance(restored_cache, dict):
        raise ValueError("Snapshot 'cache' must be a JSON object")

    restored_models = _decode_value(data.get("registered_models", {}))
    if not isinstance(restored_models, dict):
        raise ValueError("Snapshot 'registered_models' must be a JSON object")

    return restored_state, restored_cache, restored_models


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    snapshot_json = export_snapshot()
    return Response(
        snapshot_json,
        status=200,
        mimetype="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="state-backup.json"',
            "Cache-Control": "no-store",
        },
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

    if not raw_bytes:
        return jsonify({"status": "error", "error": "Missing 'snapshot' payload"}), 400

    try:
        restored_state, restored_cache, restored_models = parse_snapshot(raw_bytes)
    except (ValueError, TypeError) as exc:
        return jsonify({"status": "error", "error": str(exc)}), 400

    STATE.clear()
    STATE.update(restored_state)

    CACHE.clear()
    CACHE.update(restored_cache)

    REGISTERED_MODELS.clear()
    REGISTERED_MODELS.update(restored_models)

    return jsonify(
        {
            "status": "restored",
            "state": _encode_value(STATE),
            "cache_entries": len(CACHE),
            "registered_models": len(REGISTERED_MODELS),
        }
    ), 200


@app.route("/")
def index():
    return render_template(
        "index.html",
        state=STATE,
        cache=CACHE,
        registered_models=REGISTERED_MODELS,
    )


if __name__ == "__main__":
    app.run()
