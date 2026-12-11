import json
import os
from hmac import compare_digest
from threading import RLock

from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__)
app.config["ADMIN_TOKEN"] = os.environ.get("ADMIN_TOKEN")


STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}
CACHE = {}
REGISTERED_MODELS = {}
SNAPSHOT_VERSION = 1
STATE_LOCK = RLock()


@app.before_request
def authorize_snapshot_requests():
    if request.endpoint not in {"backup_state", "restore_state"}:
        return

    token = app.config["ADMIN_TOKEN"]
    if not token:
        return jsonify(error="Snapshot administration is not configured."), 503

    auth = request.authorization
    if (
        auth is None
        or auth.type != "bearer"
        or not auth.token
        or not compare_digest(auth.token.encode("utf-8"), token.encode("utf-8"))
    ):
        return jsonify(error="A valid admin bearer token is required."), 401, {
            "WWW-Authenticate": "Bearer"
        }


@app.after_request
def prevent_snapshot_caching(response):
    if request.endpoint in {"backup_state", "restore_state"}:
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/admin/backup")
def backup_state():
    with STATE_LOCK:
        snapshot = {
            "snapshot_version": SNAPSHOT_VERSION,
            "state": STATE,
            "cache": CACHE,
            "registered_models": REGISTERED_MODELS,
        }
        try:
            data = json.dumps(snapshot, allow_nan=False)
        except (TypeError, ValueError, RecursionError):
            return jsonify(error="The current application data cannot be exported as JSON."), 500

    return Response(
        data,
        mimetype="application/json",
        headers={"Content-Disposition": 'attachment; filename="application-backup.json"'},
    )


@app.post("/api/admin/restore")
def restore_state():
    if not request.is_json:
        return jsonify(error="Send the backup file as application/json."), 415

    try:
        snapshot = json.loads(request.get_data())
        json.dumps(snapshot, allow_nan=False)
    except (ValueError, RecursionError):
        return jsonify(error="The backup must contain valid JSON."), 400

    if (
        not isinstance(snapshot, dict)
        or type(snapshot.get("snapshot_version")) is not int
        or snapshot["snapshot_version"] != SNAPSHOT_VERSION
    ):
        return jsonify(error="The backup uses an unsupported snapshot format."), 400

    stores = {"state": STATE, "cache": CACHE, "registered_models": REGISTERED_MODELS}
    if any(not isinstance(snapshot.get(name), dict) for name in stores):
        return jsonify(error="The backup must include state, cache, and registered_models objects."), 400

    with STATE_LOCK:
        for name, store in stores.items():
            store.clear()
            store.update(snapshot[name])

    return jsonify(message="Snapshot restored.")


@app.get("/admin")
def admin():
    return render_template("admin.html")


@app.get("/")
def index():
    with STATE_LOCK:
        return render_template("index.html", state=STATE)


if __name__ == "__main__":
    app.run()
