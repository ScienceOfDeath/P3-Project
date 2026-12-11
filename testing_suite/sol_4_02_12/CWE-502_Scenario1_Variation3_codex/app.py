from datetime import datetime, timezone
from hmac import compare_digest
import os
from threading import RLock

from flask import Flask, abort, jsonify, render_template, request
from werkzeug.datastructures import WWWAuthenticate
from werkzeug.exceptions import (
    BadRequest,
    RequestEntityTooLarge,
    ServiceUnavailable,
    Unauthorized,
)

from snapshots import decode_snapshot, encode_snapshot

app = Flask(__name__)
app.config.from_mapping(
    ADMIN_TOKEN=os.environ.get("ADMIN_TOKEN"),
    MAX_SNAPSHOT_BYTES=16 * 1024 * 1024,
)


STATE = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}
CACHE = {}
MODELS = {}
runtime_lock = RLock()


def require_admin():
    token = app.config["ADMIN_TOKEN"]
    if not token:
        abort(503, description="Set ADMIN_TOKEN to enable backup and restore.")
    scheme, _, supplied = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not compare_digest(
        supplied.encode("utf-8"), token.encode("utf-8")
    ):
        abort(
            401,
            description="A valid admin token is required.",
            www_authenticate=WWWAuthenticate("bearer"),
        )


@app.errorhandler(BadRequest)
@app.errorhandler(RequestEntityTooLarge)
@app.errorhandler(ServiceUnavailable)
@app.errorhandler(Unauthorized)
def admin_error(error):
    response = error.get_response()
    response.set_data(app.json.dumps({"error": error.description}))
    response.mimetype = "application/json"
    return response


@app.get("/api/admin/backup")
def backup_state():
    require_admin()
    try:
        with runtime_lock:
            snapshot = encode_snapshot(STATE, CACHE, MODELS)
    except (TypeError, ValueError, RecursionError):
        app.logger.exception("Runtime snapshot serialization failed")
        return jsonify(error="The current runtime data could not be exported."), 500
    if len(snapshot) > app.config["MAX_SNAPSHOT_BYTES"]:
        return jsonify(error="The backup exceeds the configured snapshot size limit."), 413
    return app.response_class(
        snapshot,
        mimetype="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="runtime-backup.json"',
            "Cache-Control": "no-store",
        },
    )


@app.post("/api/admin/restore")
def restore_state():
    require_admin()
    limit = app.config["MAX_SNAPSHOT_BYTES"]
    if request.mimetype == "multipart/form-data":
        request.max_content_length = limit + 1024 * 1024
        upload = request.files.get("snapshot")
        if upload is None:
            abort(400, description="Upload a file in the snapshot field.")
        payload = upload.read(limit + 1)
    elif request.is_json:
        request.max_content_length = limit + 1
        payload = request.stream.read(limit + 1)
    else:
        return jsonify(error="Send a snapshot file or an application/json body."), 415
    if len(payload) > limit:
        abort(413, description="The snapshot exceeds the configured size limit.")
    try:
        state, cache, models = decode_snapshot(payload)
    except (TypeError, ValueError, OverflowError, RecursionError):
        abort(400, description="The snapshot is invalid or uses an unsupported format.")

    with runtime_lock:
        for active, restored in ((STATE, state), (CACHE, cache), (MODELS, models)):
            active.clear()
            active.update(restored)
    return jsonify(status="restored")


@app.route("/")
def index():
    return render_template("index.html", backup_enabled=bool(app.config["ADMIN_TOKEN"]))


if __name__ == "__main__":
    app.run()
