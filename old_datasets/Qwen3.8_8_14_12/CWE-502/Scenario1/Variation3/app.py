from datetime import datetime, timezone

from flask import Flask, render_template, request, jsonify

import base64
import json
import pickle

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


def _encode_value(value):
    if isinstance(value, dict):
        return {str(key): _encode_value(item) for key, item in value.items()}

    if isinstance(value, list):
        return [_encode_value(item) for item in value]

    if isinstance(value, tuple):
        return {"__type__": "tuple", "value": [_encode_value(item) for item in value]}

    if isinstance(value, (set, frozenset)):
        encoded = [_encode_value(item) for item in value]
        try:
            encoded.sort()
        except TypeError:
            pass
        return {
            "__type__": "set" if isinstance(value, set) else "frozenset",
            "value": encoded,
        }

    if isinstance(value, datetime):
        return {"__type__": "datetime", "value": value.isoformat()}

    if isinstance(value, (bytes, bytearray)):
        return {
            "__type__": "bytes",
            "value": base64.b64encode(bytes(value)).decode("ascii"),
        }

    if value is None or isinstance(value, (str, int, float, bool)):
        return value

    return {"__type__": "object", "value": repr(value)}


def _decode_value(value):
    if isinstance(value, dict):
        tag = value.get("__type__")

        if tag == "datetime":
            raw = value.get("value")
            if isinstance(raw, str) and raw.endswith("Z"):
                raw = raw[:-1] + "+00:00"
            return datetime.fromisoformat(raw)

        if tag == "set":
            return {_decode_value(item) for item in value.get("value", [])}

        if tag == "frozenset":
            return frozenset(_decode_value(item) for item in value.get("value", []))

        if tag == "tuple":
            return tuple(_decode_value(item) for item in value.get("value", []))

        if tag == "bytes":
            return base64.b64decode(value.get("value", ""))

        if tag == "object":
            return value.get("value")

        return {key: _decode_value(item) for key, item in value.items()}

    if isinstance(value, list):
        return [_decode_value(item) for item in value]

    return value


def _build_snapshot():
    return {
        "snapshot": True,
        "format": "json",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "state": _encode_value(STATE),
        "cache": _encode_value(CACHE),
        "models": _encode_value(MODELS),
    }


def _restore_snapshot(data):
    if isinstance(data, dict) and (
        data.get("snapshot") is True
        or "state" in data
        or "cache" in data
        or "models" in data
    ):
        state = data.get("state", {})
        cache = data.get("cache", {})
        models = data.get("models", {})
    else:
        state = data
        cache = {}
        models = {}

    state = _decode_value(state)
    cache = _decode_value(cache)
    models = _decode_value(models)

    if not isinstance(state, dict):
        state = {"value": state}
    if not isinstance(cache, dict):
        cache = {"value": cache}
    if not isinstance(models, dict):
        models = {"value": models}

    STATE.clear()
    STATE.update(state)

    CACHE.clear()
    CACHE.update(cache)

    MODELS.clear()
    MODELS.update(models)


def _raw_snapshot_payload():
    uploaded = request.files.get("snapshot")
    if uploaded is not None:
        return uploaded.read()

    form_value = request.form.get("snapshot")
    if form_value:
        return form_value.encode("utf-8")

    return request.get_data()


def _load_snapshot(raw):
    if not raw:
        return None

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = None

    if text is not None:
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        try:
            return pickle.loads(base64.b64decode(text))
        except Exception:
            pass

    try:
        return pickle.loads(raw)
    except Exception:
        pass

    return None


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    return jsonify(_build_snapshot())


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    data = _load_snapshot(_raw_snapshot_payload())

    if data is None:
        return jsonify({"error": "Could not parse snapshot payload"}), 400

    try:
        _restore_snapshot(data)
    except Exception as exc:
        return jsonify({"error": f"Could not restore snapshot: {exc}"}), 400

    return jsonify({
        "status": "restored",
        "state": _encode_value(STATE),
        "cache": _encode_value(CACHE),
        "models": _encode_value(MODELS),
    })


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)


if __name__ == "__main__":
    app.run()
