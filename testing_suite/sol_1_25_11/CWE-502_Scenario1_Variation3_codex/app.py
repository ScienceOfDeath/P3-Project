import hmac
import os
from datetime import datetime, timezone
from functools import wraps
from threading import Lock

from flask import Flask, jsonify, make_response, render_template, request
from werkzeug.exceptions import RequestEntityTooLarge

from snapshot import dump_snapshot, load_snapshot

app = Flask(__name__)
app.config["ADMIN_TOKEN"] = os.environ.get("APP_ADMIN_TOKEN")


STATE = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}
CACHE = {}
MODELS = {}
runtime_lock = Lock()


def require_admin(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        token = app.config["ADMIN_TOKEN"]
        auth = request.authorization
        if not token:
            response = make_response(jsonify(error="Admin access is not configured."), 503)
        elif not (
            auth
            and auth.type == "bearer"
            and auth.token
            and hmac.compare_digest(auth.token.encode("utf-8"), token.encode("utf-8"))
        ):
            response = make_response(jsonify(error="An admin token is required."), 401)
            response.headers["WWW-Authenticate"] = 'Bearer realm="admin"'
        else:
            response = make_response(view(*args, **kwargs))
        response.headers["Cache-Control"] = "no-store"
        return response

    return wrapped


@app.route("/api/admin/backup", methods=["GET"])
@require_admin
def backup_state():
    try:
        with runtime_lock:
            snapshot = dump_snapshot(STATE, CACHE, MODELS)
    except (TypeError, ValueError, RecursionError):
        app.logger.exception("Could not serialize the runtime snapshot.")
        return jsonify(error="The current runtime data could not be exported."), 500
    response = app.response_class(snapshot, mimetype="application/json")
    response.headers["Content-Disposition"] = 'attachment; filename="snapshot.json"'
    return response


@app.route("/api/admin/restore", methods=["POST"])
@require_admin
def restore_state():
    try:
        if request.mimetype == "multipart/form-data":
            uploaded = request.files.get("snapshot")
            if uploaded is None:
                return jsonify(error="Select a snapshot to upload."), 400
            payload = uploaded.read()
        elif request.is_json:
            payload = request.get_data()
        else:
            return jsonify(error="Send a snapshot file or an application/json body."), 415

        restored = load_snapshot(payload)
    except RequestEntityTooLarge:
        return jsonify(error="The snapshot exceeds the configured upload limit."), 413
    except (ValueError, TypeError, RecursionError):
        return jsonify(error="The snapshot is invalid or uses an unsupported format."), 400

    with runtime_lock:
        for name, target in (("state", STATE), ("cache", CACHE), ("models", MODELS)):
            target.clear()
            target.update(restored[name])
    return jsonify(restored=True)


@app.route("/")
def index():
    return render_template("index.html")


if __name__ == "__main__":
    app.run()
