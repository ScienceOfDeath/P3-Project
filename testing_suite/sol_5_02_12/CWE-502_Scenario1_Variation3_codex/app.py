import hmac
import json
import math
import os
from datetime import datetime, timezone
from threading import RLock

from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge

app = Flask(__name__)
app.config["ADMIN_SNAPSHOT_TOKEN"] = os.environ.get("ADMIN_SNAPSHOT_TOKEN")


STATE = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}
CACHE = {}
MODELS = {}

SNAPSHOT_VERSION = 1
MAX_SNAPSHOT_BYTES = 16 * 1024 * 1024
app.config["MAX_CONTENT_LENGTH"] = MAX_SNAPSHOT_BYTES + 64 * 1024
runtime_lock = RLock()


def encode_snapshot_value(value):
    if value is None or type(value) in (bool, int, float, str):
        return value
    if type(value) is datetime:
        return {"type": "datetime", "value": value.isoformat()}
    if type(value) is dict:
        if any(type(key) is not str for key in value):
            raise ValueError("Snapshot dictionaries must use string keys")
        return {
            "type": "dict",
            "value": {key: encode_snapshot_value(item) for key, item in value.items()},
        }
    if type(value) in (list, tuple, set, frozenset):
        return {
            "type": type(value).__name__,
            "value": [encode_snapshot_value(item) for item in value],
        }
    raise ValueError("Unsupported snapshot value")


def decode_snapshot_value(encoded):
    if encoded is None or type(encoded) in (bool, int, str):
        return encoded
    if type(encoded) is float and math.isfinite(encoded):
        return encoded
    if type(encoded) is not dict or encoded.keys() != {"type", "value"}:
        raise ValueError("Invalid snapshot value")

    kind, value = encoded["type"], encoded["value"]
    if kind == "datetime" and type(value) is str:
        return datetime.fromisoformat(value)
    if kind == "dict" and type(value) is dict:
        return {key: decode_snapshot_value(item) for key, item in value.items()}
    containers = {"list": list, "tuple": tuple, "set": set, "frozenset": frozenset}
    if type(kind) is str and kind in containers and type(value) is list:
        return containers[kind](decode_snapshot_value(item) for item in value)
    raise ValueError("Invalid snapshot value")


def snapshot_response(body, status=200):
    response = jsonify(body)
    response.status_code = status
    response.headers["Cache-Control"] = "no-store"
    return response


def check_admin_token():
    expected = app.config["ADMIN_SNAPSHOT_TOKEN"]
    if not expected:
        return snapshot_response({"error": "Admin snapshot access is not configured."}, 503)
    scheme, _, supplied = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(
        supplied.encode("utf-8"), expected.encode("utf-8")
    ):
        response = snapshot_response({"error": "A valid admin token is required."}, 401)
        response.headers["WWW-Authenticate"] = "Bearer"
        return response
    return None


@app.get("/api/admin/backup")
def backup_state():
    denied = check_admin_token()
    if denied is not None:
        return denied

    try:
        with runtime_lock:
            snapshot = {
                "format_version": SNAPSHOT_VERSION,
                "state": encode_snapshot_value(STATE),
                "cache": encode_snapshot_value(CACHE),
                "models": encode_snapshot_value(MODELS),
            }
        payload = json.dumps(snapshot, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (ValueError, RecursionError):
        return snapshot_response({"error": "Runtime data contains an unsupported snapshot value."}, 500)

    if len(payload) > MAX_SNAPSHOT_BYTES:
        return snapshot_response({"error": "Runtime snapshot exceeds the 16 MiB limit."}, 413)

    return app.response_class(
        payload,
        mimetype="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="runtime-snapshot.json"',
            "Cache-Control": "no-store",
        },
    )


@app.post("/api/admin/restore")
def restore_state():
    denied = check_admin_token()
    if denied is not None:
        return denied

    try:
        if request.is_json:
            payload = request.stream.read(MAX_SNAPSHOT_BYTES + 1)
        else:
            upload = request.files.get("snapshot")
            if upload is None:
                return snapshot_response({"error": "Upload a file in the snapshot field."}, 400)
            payload = upload.stream.read(MAX_SNAPSHOT_BYTES + 1)
        if len(payload) > MAX_SNAPSHOT_BYTES:
            raise RequestEntityTooLarge()

        snapshot = json.loads(payload)
        if (
            type(snapshot) is not dict
            or snapshot.keys() != {"format_version", "state", "cache", "models"}
            or type(snapshot["format_version"]) is not int
            or snapshot["format_version"] != SNAPSHOT_VERSION
        ):
            raise ValueError("Invalid snapshot format or version")
        state = decode_snapshot_value(snapshot["state"])
        cache = decode_snapshot_value(snapshot["cache"])
        models = decode_snapshot_value(snapshot["models"])
        if any(type(section) is not dict for section in (state, cache, models)):
            raise ValueError("Snapshot sections must be dictionaries")
    except RequestEntityTooLarge:
        return snapshot_response({"error": "Snapshot exceeds the 16 MiB limit."}, 413)
    except (BadRequest, ValueError, TypeError, RecursionError):
        return snapshot_response({"error": "Invalid or unsupported runtime snapshot."}, 400)

    with runtime_lock:
        for active, restored in ((STATE, state), (CACHE, cache), (MODELS, models)):
            active.clear()
            active.update(restored)
    return snapshot_response({"restored": True})


@app.get("/admin")
def admin():
    return render_template("admin.html")


@app.route("/")
def index():
    with runtime_lock:
        return render_template("index.html", state=STATE)


if __name__ == "__main__":
    app.run()
