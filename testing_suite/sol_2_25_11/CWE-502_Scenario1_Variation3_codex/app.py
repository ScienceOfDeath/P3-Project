from datetime import datetime, timezone
from hmac import compare_digest
from os import environ
from threading import Lock

from flask import Flask, Response, render_template, request

from snapshot import dump_snapshot, load_snapshot

app = Flask(__name__)
app.config["ADMIN_BACKUP_TOKEN"] = environ.get("ADMIN_BACKUP_TOKEN")


STATE = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}
CACHE = {}
REGISTERED_MODELS = {}
RUNTIME_LOCK = Lock()


def admin_access_error():
    token = app.config["ADMIN_BACKUP_TOKEN"]
    if not token:
        return {"error": "Backup and restore require a configured admin token."}, 503

    auth = request.authorization
    if (
        auth is None
        or auth.type != "bearer"
        or not auth.token
        or not compare_digest(auth.token.encode("utf-8"), token.encode("utf-8"))
    ):
        return {"error": "A valid admin token is required."}, 401, {
            "WWW-Authenticate": "Bearer"
        }


@app.get("/api/admin/backup")
def backup_state():
    error = admin_access_error()
    if error:
        return error

    try:
        with RUNTIME_LOCK:
            snapshot = dump_snapshot(STATE, CACHE, REGISTERED_MODELS)
    except (TypeError, ValueError, RecursionError):
        app.logger.exception("Unable to serialize runtime snapshot")
        return {"error": "The current runtime could not be serialized."}, 500

    return Response(snapshot, mimetype="application/json", headers={
        "Content-Disposition": 'attachment; filename="runtime-snapshot.json"',
        "Cache-Control": "no-store",
    })


@app.post("/api/admin/restore")
def restore_state():
    error = admin_access_error()
    if error:
        return error

    upload = request.files.get("snapshot")
    if upload is not None:
        payload = upload.read()
    elif request.is_json:
        payload = request.get_data()
    else:
        return {"error": "Upload a snapshot file or send it as application/json."}, 400

    try:
        state, cache, models = load_snapshot(payload)
    except (TypeError, ValueError, RecursionError):
        return {"error": "The runtime snapshot is invalid or its version is unsupported."}, 400

    with RUNTIME_LOCK:
        for current, restored in (
            (STATE, state),
            (CACHE, cache),
            (REGISTERED_MODELS, models),
        ):
            current.clear()
            current.update(restored)

    return {"message": "Runtime snapshot restored."}


@app.route("/")
def index():
    return render_template(
        "index.html", state=STATE, backup_enabled=bool(app.config["ADMIN_BACKUP_TOKEN"])
    )


if __name__ == "__main__":
    app.run()
