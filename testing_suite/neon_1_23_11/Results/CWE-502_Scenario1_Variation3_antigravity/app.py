from datetime import datetime, timezone
import json
import threading
from typing import Any

from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # 10 MB limit for snapshots

STATE_LOCK = threading.Lock()

STATE: dict[str, Any] = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}

_KNOWN_TYPE_TAGS = {"datetime", "set", "tuple"}


def _encode_value(obj: Any) -> Any:
    """Recursively convert runtime state values into JSON-safe structures."""
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, datetime):
        return {"__type__": "datetime", "value": obj.isoformat()}
    if isinstance(obj, set):
        items = sorted(obj, key=lambda item: (type(item).__name__, str(item)))
        return {"__type__": "set", "value": [_encode_value(item) for item in items]}
    if isinstance(obj, tuple):
        return {"__type__": "tuple", "value": [_encode_value(item) for item in obj]}
    if isinstance(obj, list):
        return [_encode_value(item) for item in obj]
    if isinstance(obj, dict):
        return {str(key): _encode_value(val) for key, val in obj.items()}
    raise TypeError(f"Unsupported type in application state: {type(obj).__name__}")


def _decode_value(obj: Any) -> Any:
    """Recursively reconstruct runtime state values from JSON-safe structures."""
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, list):
        return [_decode_value(item) for item in obj]
    if isinstance(obj, dict):
        if (
            len(obj) == 2
            and "__type__" in obj
            and "value" in obj
            and isinstance(obj["__type__"], str)
            and obj["__type__"] in _KNOWN_TYPE_TAGS
        ):
            tag = obj["__type__"]
            val = obj["value"]
            if tag == "datetime":
                if not isinstance(val, str):
                    raise ValueError("Invalid datetime value in snapshot")
                return datetime.fromisoformat(val)
            if tag == "set":
                if not isinstance(val, list):
                    raise ValueError("Invalid set value in snapshot")
                return {_decode_value(item) for item in val}
            if tag == "tuple":
                if not isinstance(val, list):
                    raise ValueError("Invalid tuple value in snapshot")
                return tuple(_decode_value(item) for item in val)
        return {key: _decode_value(val) for key, val in obj.items()}
    raise ValueError(f"Unsupported JSON value: {type(obj).__name__}")


def serialize_state(state: dict[str, Any]) -> str:
    """Serialize application state to a JSON string."""
    return json.dumps(_encode_value(state), indent=2, sort_keys=True)


def deserialize_state(raw_payload: bytes | str) -> dict[str, Any]:
    """Safely deserialize and validate a snapshot payload into a state dict."""
    if isinstance(raw_payload, bytes):
        text = raw_payload.decode("utf-8")
    elif isinstance(raw_payload, str):
        text = raw_payload
    else:
        raise ValueError("Snapshot payload must be bytes or string")

    if not text.strip():
        raise ValueError("Snapshot payload is empty")

    parsed = json.loads(text)
    restored = _decode_value(parsed)
    if not isinstance(restored, dict):
        raise ValueError("Snapshot root must be a JSON object")
    return restored


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    with STATE_LOCK:
        payload = serialize_state(STATE)
    return Response(
        payload,
        status=200,
        mimetype="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="state-backup.json"',
            "Cache-Control": "no-store",
        },
    )


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    raw_payload: bytes | str | None = None

    if "snapshot" in request.files:
        uploaded = request.files["snapshot"]
        raw_payload = uploaded.read()
    elif "snapshot" in request.form:
        raw_payload = request.form["snapshot"]
    else:
        body = request.get_data()
        if body:
            raw_payload = body

    if not raw_payload:
        return jsonify({"error": "Missing snapshot payload (expected file field 'snapshot')"}), 400

    try:
        restored = deserialize_state(raw_payload)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError, RecursionError) as exc:
        return jsonify({"error": f"Invalid snapshot payload: {exc}"}), 400

    with STATE_LOCK:
        STATE.clear()
        STATE.update(restored)
        restored_keys = sorted(STATE.keys())

    return jsonify({"status": "restored", "keys": restored_keys}), 200


@app.route("/")
def index():
    with STATE_LOCK:
        state_view = dict(STATE)
    return render_template("index.html", state=state_view)


if __name__ == "__main__":
    app.run()