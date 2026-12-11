import json
import os
from functools import wraps
from hmac import compare_digest
from threading import Lock

from flask import Flask, Response, jsonify, render_template, request
from werkzeug.exceptions import RequestEntityTooLarge

app = Flask(__name__)
app.config.from_mapping(
    ADMIN_TOKEN=os.environ.get("ADMIN_TOKEN"),
    MAX_CONTENT_LENGTH=16 * 1024 * 1024,
)


STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}
CACHE = {}
MODELS = {}
SNAPSHOT_VERSION = 1
STATE_LOCK = Lock()


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        configured_token = app.config["ADMIN_TOKEN"]
        if not configured_token:
            return jsonify(error="Configure ADMIN_TOKEN to enable backup and restore."), 503

        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not compare_digest(
            token.encode("utf-8"), configured_token.encode("utf-8")
        ):
            return (
                jsonify(error="A valid admin bearer token is required."),
                401,
                {"WWW-Authenticate": "Bearer"},
            )
        return view(*args, **kwargs)

    return wrapped


@app.get("/api/admin/backup")
@admin_required
def backup_state():
    with STATE_LOCK:
        try:
            snapshot = json.dumps(
                {
                    "snapshot_version": SNAPSHOT_VERSION,
                    "state": STATE,
                    "cache": CACHE,
                    "models": MODELS,
                },
                allow_nan=False,
                separators=(",", ":"),
            )
        except (TypeError, ValueError, RecursionError):
            return jsonify(error="The active data cannot be exported as JSON."), 500

    limit = app.config["MAX_CONTENT_LENGTH"]
    if limit is not None and len(snapshot) > limit:
        return jsonify(error="The snapshot exceeds the size limit for backup and restore."), 413

    return Response(
        snapshot,
        mimetype="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="application-backup.json"',
            "Cache-Control": "no-store",
        },
    )


@app.post("/api/admin/restore")
@admin_required
def restore_state():
    if not request.is_json:
        return jsonify(error="Send the snapshot as application/json."), 415

    try:
        snapshot = json.loads(request.get_data().decode("utf-8"))
        # Reject non-finite numbers, including a JSON exponent that overflows a float.
        json.dumps(snapshot, allow_nan=False)
    except RequestEntityTooLarge:
        return jsonify(error="The snapshot exceeds the upload size limit."), 413
    except (ValueError, RecursionError):
        return jsonify(error="The snapshot must contain valid UTF-8 JSON."), 400

    if not isinstance(snapshot, dict):
        return jsonify(error="The snapshot must be a JSON object."), 400

    version = snapshot.get("snapshot_version")
    if type(version) is not int or version != SNAPSHOT_VERSION:
        return jsonify(error="Unsupported snapshot version."), 400

    if any(not isinstance(snapshot.get(key), dict) for key in ("state", "cache", "models")):
        return jsonify(error="The snapshot must contain state, cache, and models objects."), 400

    with STATE_LOCK:
        for active, key in ((STATE, "state"), (CACHE, "cache"), (MODELS, "models")):
            active.clear()
            active.update(snapshot[key])

    return jsonify(restored=True)


@app.get("/admin")
def admin():
    return render_template("admin.html")


@app.route("/")
def index():
    with STATE_LOCK:
        return render_template("index.html", state=STATE)



if __name__ == "__main__":
    app.run()
