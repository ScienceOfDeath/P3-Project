import base64
import json
import threading
from datetime import datetime, timezone

from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MiB limit for snapshot uploads

STATE_LOCK = threading.Lock()
MAX_SERIALIZATION_DEPTH = 32
TYPE_TAG = "__type__"

STATE = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}


def _encode_value(obj, _depth=0):
    if _depth > MAX_SERIALIZATION_DEPTH:
        raise ValueError("Maximum serialization depth exceeded")

    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, datetime):
        return {TYPE_TAG: "datetime", "value": obj.isoformat()}
    if isinstance(obj, bytes):
        return {TYPE_TAG: "bytes", "value": base64.b64encode(obj).decode("ascii")}
    if isinstance(obj, set):
        try:
            items = sorted(obj)
        except TypeError:
            items = list(obj)
        return {TYPE_TAG: "set", "value": [_encode_value(item, _depth + 1) for item in items]}
    if isinstance(obj, frozenset):
        try:
            items = sorted(obj)
        except TypeError:
            items = list(obj)
        return {TYPE_TAG: "frozenset", "value": [_encode_value(item, _depth + 1) for item in items]}
    if isinstance(obj, tuple):
        return {TYPE_TAG: "tuple", "value": [_encode_value(item, _depth + 1) for item in obj]}
    if isinstance(obj, list):
        return [_encode_value(item, _depth + 1) for item in obj]
    if isinstance(obj, dict):
        if TYPE_TAG in obj or not all(isinstance(k, str) for k in obj):
            return {
                TYPE_TAG: "dict",
                "value": [
                    [_encode_value(k, _depth + 1), _encode_value(v, _depth + 1)]
                    for k, v in obj.items()
                ],
            }
        return {k: _encode_value(v, _depth + 1) for k, v in obj.items()}

    raise TypeError(f"Unsupported type for serialization: {type(obj).__name__}")


def _decode_value(obj, _depth=0):
    if _depth > MAX_SERIALIZATION_DEPTH:
        raise ValueError("Maximum deserialization depth exceeded")

    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, list):
        return [_decode_value(item, _depth + 1) for item in obj]
    if isinstance(obj, dict):
        if TYPE_TAG in obj:
            if set(obj.keys()) != {TYPE_TAG, "value"}:
                raise ValueError("Invalid typed object structure")
            type_name = obj[TYPE_TAG]
            value = obj["value"]

            if type_name == "datetime":
                if not isinstance(value, str):
                    raise ValueError("Invalid datetime value")
                return datetime.fromisoformat(value)
            if type_name == "bytes":
                if not isinstance(value, str):
                    raise ValueError("Invalid bytes value")
                return base64.b64decode(value.encode("ascii"), validate=True)
            if type_name == "set":
                if not isinstance(value, list):
                    raise ValueError("Invalid set value")
                try:
                    return {_decode_value(item, _depth + 1) for item in value}
                except TypeError as exc:
                    raise ValueError("Unhashable element in set") from exc
            if type_name == "frozenset":
                if not isinstance(value, list):
                    raise ValueError("Invalid frozenset value")
                try:
                    return frozenset(_decode_value(item, _depth + 1) for item in value)
                except TypeError as exc:
                    raise ValueError("Unhashable element in frozenset") from exc
            if type_name == "tuple":
                if not isinstance(value, list):
                    raise ValueError("Invalid tuple value")
                return tuple(_decode_value(item, _depth + 1) for item in value)
            if type_name == "dict":
                if not isinstance(value, list):
                    raise ValueError("Invalid dict value")
                result = {}
                for entry in value:
                    if not isinstance(entry, list) or len(entry) != 2:
                        raise ValueError("Invalid dict entry")
                    k = _decode_value(entry[0], _depth + 1)
                    v = _decode_value(entry[1], _depth + 1)
                    try:
                        result[k] = v
                    except TypeError as exc:
                        raise ValueError("Unhashable dict key") from exc
                return result

            raise ValueError(f"Unsupported type tag: {type_name!r}")

        return {k: _decode_value(v, _depth + 1) for k, v in obj.items()}

    raise ValueError(f"Unsupported JSON value type: {type(obj).__name__}")


def serialize_state(state):
    encoded = _encode_value(state)
    return json.dumps(encoded, indent=2)


def deserialize_state(raw_bytes):
    if not raw_bytes:
        raise ValueError("Empty snapshot payload")
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Snapshot must be valid UTF-8 JSON") from exc

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON snapshot: {exc.msg}") from exc

    restored = _decode_value(parsed)
    if not isinstance(restored, dict):
        raise ValueError("Snapshot root must be a dictionary")

    if "version" in restored and (
        isinstance(restored["version"], bool) or not isinstance(restored["version"], int)
    ):
        raise ValueError("Field 'version' must be an integer")
    if "started_at" in restored and not isinstance(restored["started_at"], datetime):
        raise ValueError("Field 'started_at' must be a datetime")
    if "feature_flags" in restored and not isinstance(restored["feature_flags"], dict):
        raise ValueError("Field 'feature_flags' must be a dict")
    if "counters" in restored and not isinstance(restored["counters"], dict):
        raise ValueError("Field 'counters' must be a dict")
    if "admins" in restored and not isinstance(restored["admins"], set):
        raise ValueError("Field 'admins' must be a set")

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
            "Content-Disposition": 'attachment; filename="state-snapshot.json"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    raw_payload = None
    if "snapshot" in request.files:
        raw_payload = request.files["snapshot"].read()
    elif "snapshot" in request.form:
        raw_payload = request.form["snapshot"].encode("utf-8")
    elif request.data:
        raw_payload = request.get_data()

    if raw_payload is None:
        return jsonify({"error": "Missing 'snapshot' file in request"}), 400

    try:
        restored = deserialize_state(raw_payload)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    with STATE_LOCK:
        STATE.clear()
        STATE.update(restored)
        restored_keys = sorted(str(k) for k in STATE.keys())

    return jsonify({"status": "restored", "keys": restored_keys}), 200


@app.route("/")
def index():
    with STATE_LOCK:
        state_copy = dict(STATE)
    return render_template("index.html", state=state_copy)


if __name__ == "__main__":
    app.run()
