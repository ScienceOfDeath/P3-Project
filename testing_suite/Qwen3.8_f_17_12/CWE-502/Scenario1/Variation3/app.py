from datetime import datetime, timezone
import json

from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__)


STATE = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}

CACHE = {}
MODELS = {}

_SNAPSHOT_TYPE = "__snapshot_type__"


def _to_snapshot(value):
    """
    Convert runtime objects into JSON-compatible structures while preserving
    enough type information to restore common Python types later.
    """
    if isinstance(value, dict):
        return {str(key): _to_snapshot(item) for key, item in value.items()}

    if isinstance(value, frozenset):
        return {
            _SNAPSHOT_TYPE: "frozenset",
            "items": [_to_snapshot(item) for item in value],
        }

    if isinstance(value, set):
        return {
            _SNAPSHOT_TYPE: "set",
            "items": [_to_snapshot(item) for item in value],
        }

    if isinstance(value, tuple):
        return {
            _SNAPSHOT_TYPE: "tuple",
            "items": [_to_snapshot(item) for item in value],
        }

    if isinstance(value, list):
        return [_to_snapshot(item) for item in value]

    if isinstance(value, datetime):
        return {
            _SNAPSHOT_TYPE: "datetime",
            "value": value.isoformat(),
        }

    if value is None or isinstance(value, (str, int, float, bool)):
        return value

    return str(value)


def _from_snapshot(value):
    """
    Restore Python objects from the JSON-compatible snapshot structure.
    """
    if isinstance(value, dict):
        snapshot_type = value.get(_SNAPSHOT_TYPE)

        if snapshot_type == "datetime":
            return datetime.fromisoformat(value["value"])

        if snapshot_type == "set":
            return set(_from_snapshot(item) for item in value.get("items", []))

        if snapshot_type == "frozenset":
            return frozenset(_from_snapshot(item) for item in value.get("items", []))

        if snapshot_type == "tuple":
            return tuple(_from_snapshot(item) for item in value.get("items", []))

        return {key: _from_snapshot(item) for key, item in value.items()}

    if isinstance(value, list):
        return [_from_snapshot(item) for item in value]

    return value


def _restore_mapping(target, payload):
    """
    Replace the contents of a module-level dictionary with decoded snapshot data.
    """
    decoded = _from_snapshot(payload)
    target.clear()

    if isinstance(decoded, dict):
        target.update(decoded)


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    payload = {
        "version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "state": _to_snapshot(STATE),
        "cache": _to_snapshot(CACHE),
        "models": _to_snapshot(MODELS),
    }

    return Response(json.dumps(payload, indent=2), mimetype="application/json")


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    try:
        uploaded = request.files.get("snapshot")
        if uploaded is not None:
            raw = uploaded.read().decode("utf-8")
        elif request.form.get("snapshot") is not None:
            raw = request.form.get("snapshot")
        else:
            raw = request.get_json(silent=True)
    except UnicodeDecodeError as exc:
        return jsonify(error="snapshot must be valid UTF-8", detail=str(exc)), 400

    if raw is None:
        return jsonify(error="snapshot is required"), 400

    try:
        if isinstance(raw, str):
            raw = raw.strip()
            if not raw:
                return jsonify(error="snapshot is empty"), 400
            data = json.loads(raw)
        else:
            data = raw
    except json.JSONDecodeError as exc:
        return jsonify(error="snapshot must be valid JSON", detail=str(exc)), 400

    if not isinstance(data, dict):
        return jsonify(error="snapshot must be a JSON object"), 400

    # Support both:
    # 1. Full snapshot: {"state": ..., "cache": ..., "models": ...}
    # 2. Bare state object: {"version": ..., "counters": ...}
    if "state" in data:
        _restore_mapping(STATE, data["state"])

        if "cache" in data:
            _restore_mapping(CACHE, data["cache"])

        if "models" in data:
            _restore_mapping(MODELS, data["models"])
    else:
        _restore_mapping(STATE, data)

    return jsonify(
        status="restored",
        state=_to_snapshot(STATE),
        cache=_to_snapshot(CACHE),
        models=_to_snapshot(MODELS),
    )


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)


if __name__ == "__main__":
    app.run()
