import json
import math
import os
from hmac import compare_digest
from threading import RLock

from flask import Flask, Response, jsonify, render_template, request
from werkzeug.exceptions import RequestEntityTooLarge

app = Flask(__name__)
app.config.from_mapping(
    ADMIN_TOKEN=os.environ.get("ADMIN_TOKEN"),
    MAX_CONTENT_LENGTH=16 * 1024 * 1024,
)

SNAPSHOT_VERSION = 1
STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}
CACHE = {}
REGISTERED_MODELS = {}
SNAPSHOT_SECTIONS = {
    "state": STATE,
    "cache": CACHE,
    "models": REGISTERED_MODELS,
}
runtime_lock = RLock()


@app.before_request
def require_admin_token():
    if request.endpoint not in {"backup_state", "restore_state"}:
        return

    token = app.config["ADMIN_TOKEN"]
    if not token:
        return jsonify(error="The admin token is not configured."), 503

    scheme, _, credentials = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not compare_digest(
        credentials.encode("utf-8"), token.encode("utf-8")
    ):
        return (
            jsonify(error="A valid admin token is required."),
            401,
            {"WWW-Authenticate": 'Bearer realm="admin"'},
        )


@app.after_request
def prevent_snapshot_caching(response):
    if request.endpoint in {"backup_state", "restore_state"}:
        response.headers["Cache-Control"] = "no-store"
    return response


def snapshot_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate object key")
        result[key] = value
    return result


def snapshot_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite number")
    return number


@app.get("/api/admin/backup")
def backup_state():
    try:
        with runtime_lock:
            data = json.dumps(
                {"snapshot_version": SNAPSHOT_VERSION, **SNAPSHOT_SECTIONS},
                allow_nan=False,
                separators=(",", ":"),
            ).encode("utf-8")
    except (TypeError, ValueError, RecursionError):
        return jsonify(error="Runtime data could not be exported as JSON."), 500

    if len(data) > app.config["MAX_CONTENT_LENGTH"]:
        return jsonify(error="The snapshot exceeds the restore size limit."), 413

    return Response(
        data,
        mimetype="application/json",
        headers={"Content-Disposition": 'attachment; filename="runtime-backup.json"'},
    )


@app.post("/api/admin/restore")
def restore_state():
    if not request.is_json:
        return jsonify(error="Send the snapshot as application/json."), 415

    try:
        snapshot = json.loads(
            request.get_data().decode("utf-8"),
            object_pairs_hook=snapshot_object,
            parse_float=snapshot_float,
            parse_constant=snapshot_float,
        )
    except RequestEntityTooLarge:
        return jsonify(error="The snapshot exceeds the restore size limit."), 413
    except (ValueError, RecursionError):
        return jsonify(error="The snapshot must contain valid JSON."), 400

    if (
        not isinstance(snapshot, dict)
        or snapshot.keys() != {"snapshot_version", *SNAPSHOT_SECTIONS}
        or type(snapshot["snapshot_version"]) is not int
        or snapshot["snapshot_version"] != SNAPSHOT_VERSION
        or any(not isinstance(snapshot[name], dict) for name in SNAPSHOT_SECTIONS)
    ):
        return jsonify(error="Unsupported snapshot version or structure."), 400

    with runtime_lock:
        for name, section in SNAPSHOT_SECTIONS.items():
            section.clear()
            section.update(snapshot[name])

    return jsonify(restored=True)


@app.get("/")
def index():
    return render_template("index.html")


if __name__ == "__main__":
    app.run()
