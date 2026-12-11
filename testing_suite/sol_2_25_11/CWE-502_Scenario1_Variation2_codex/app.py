import hmac
import json
import os
from threading import Lock

from flask import Flask, Response, render_template, request
from werkzeug.exceptions import RequestEntityTooLarge

app = Flask(__name__)
app.config.from_mapping(
    ADMIN_BACKUP_TOKEN=os.environ.get("ADMIN_BACKUP_TOKEN"),
    MAX_CONTENT_LENGTH=10 * 1024 * 1024,
)

# Runtime data consists of JSON objects with string keys and JSON-compatible values.
STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}
CACHE = {}
MODELS = {}

# Use this lock for access to the live dictionaries in concurrent requests.
RUNTIME_LOCK = Lock()
SNAPSHOT_FORMAT_VERSION = 1


def admin_auth_error():
    token = app.config["ADMIN_BACKUP_TOKEN"]
    if not token:
        return {"error": "The backup administrator token is not configured."}, 503

    auth = request.authorization
    if not (
        auth
        and auth.type == "bearer"
        and auth.token
        and hmac.compare_digest(auth.token.encode("utf-8"), token.encode("utf-8"))
    ):
        return (
            {"error": "A valid administrator bearer token is required."},
            401,
            {"WWW-Authenticate": 'Bearer realm="backup"'},
        )
    return None


def unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def encode_snapshot(snapshot):
    return json.dumps(snapshot, allow_nan=False, separators=(",", ":")).encode("utf-8")


def snapshot_too_large(payload):
    limit = app.config["MAX_CONTENT_LENGTH"]
    return limit is not None and len(payload) > limit


@app.get("/api/admin/backup")
def backup_state():
    auth_error = admin_auth_error()
    if auth_error:
        return auth_error

    with RUNTIME_LOCK:
        try:
            payload = encode_snapshot(
                {
                    "format_version": SNAPSHOT_FORMAT_VERSION,
                    "state": STATE,
                    "cache": CACHE,
                    "models": MODELS,
                }
            )
        except (TypeError, ValueError, RecursionError):
            return {"error": "The runtime contains data that cannot be backed up as JSON."}, 500

    if snapshot_too_large(payload):
        return {"error": "The backup exceeds the configured snapshot size limit."}, 413

    return Response(
        payload,
        mimetype="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="runtime-backup.json"',
            "Cache-Control": "no-store",
        },
    )


@app.post("/api/admin/restore")
def restore_state():
    auth_error = admin_auth_error()
    if auth_error:
        return auth_error
    if not request.is_json:
        return {"error": "Send the snapshot with the application/json content type."}, 415

    try:
        snapshot = json.loads(
            request.get_data(cache=False).decode("utf-8"),
            object_pairs_hook=unique_json_object,
        )
    except RequestEntityTooLarge:
        return {"error": "The snapshot exceeds the configured size limit."}, 413
    except (ValueError, RecursionError):
        return {"error": "The snapshot must be valid UTF-8 JSON with unique object keys."}, 400

    if (
        not isinstance(snapshot, dict)
        or type(snapshot.get("format_version")) is not int
        or snapshot["format_version"] != SNAPSHOT_FORMAT_VERSION
    ):
        return {"error": "Unsupported snapshot format or version."}, 400

    live_sections = {"state": STATE, "cache": CACHE, "models": MODELS}
    restored_sections = {name: snapshot.get(name) for name in live_sections}
    if not all(isinstance(section, dict) for section in restored_sections.values()):
        return {"error": "A snapshot must contain state, cache, and models JSON objects."}, 400

    try:
        # Check that the restored data can be exported under the same JSON rules and limit.
        payload = encode_snapshot(
            {"format_version": SNAPSHOT_FORMAT_VERSION, **restored_sections}
        )
    except (ValueError, RecursionError):
        return {"error": "The snapshot contains values that cannot be backed up as JSON."}, 400

    if snapshot_too_large(payload):
        return {"error": "The snapshot exceeds the configured size limit."}, 413

    with RUNTIME_LOCK:
        for name, live in live_sections.items():
            live.clear()
            live.update(restored_sections[name])

    return {"restored": True}


@app.get("/admin/backup")
def backup_admin():
    return render_template("admin_backup.html")


@app.get("/")
def index():
    with RUNTIME_LOCK:
        return render_template("index.html", state=STATE)


if __name__ == "__main__":
    app.run()
