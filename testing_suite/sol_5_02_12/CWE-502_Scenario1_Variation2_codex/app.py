import json
import os
from hmac import compare_digest
from threading import Lock

from flask import Blueprint, Flask, Response, current_app, jsonify, render_template, request

app = Flask(__name__)
app.config["ADMIN_TOKEN"] = os.environ.get("ADMIN_TOKEN")
admin_api = Blueprint("admin_api", __name__, url_prefix="/api/admin")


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
SNAPSHOT_FORMAT_VERSION = 1
STATE_LOCK = Lock()


@admin_api.before_request
def authenticate_admin():
    token = current_app.config["ADMIN_TOKEN"]
    if not token:
        return jsonify(error="Set ADMIN_TOKEN to enable the administrative API."), 503

    scheme, _, supplied_token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not compare_digest(
        supplied_token.encode("utf-8"), token.encode("utf-8")
    ):
        return (
            jsonify(error="A valid admin bearer token is required."),
            401,
            {"WWW-Authenticate": 'Bearer realm="admin"'},
        )


@admin_api.get("/backup")
def backup_state():
    with STATE_LOCK:
        snapshot = json.dumps(
            {"format_version": SNAPSHOT_FORMAT_VERSION, **SNAPSHOT_SECTIONS},
            allow_nan=False,
        )
    return Response(
        snapshot + "\n",
        mimetype="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="backup.json"',
            "Cache-Control": "no-store",
        },
    )


@admin_api.post("/restore")
def restore_state():
    if not request.is_json:
        return jsonify(error="Send the snapshot as application/json."), 415

    try:
        snapshot = request.get_json(silent=True)
        if (
            not isinstance(snapshot, dict)
            or type(snapshot.get("format_version")) is not int
            or snapshot["format_version"] != SNAPSHOT_FORMAT_VERSION
            or snapshot.keys() != (SNAPSHOT_SECTIONS.keys() | {"format_version"})
            or any(not isinstance(snapshot[name], dict) for name in SNAPSHOT_SECTIONS)
        ):
            return jsonify(error="Expected a version 1 backup with state, cache, and models."), 400
        # Reject non-finite numbers accepted by Python's JSON parser.
        json.dumps(snapshot, allow_nan=False)
    except (ValueError, RecursionError):
        return jsonify(error="The backup contains invalid JSON values."), 400

    with STATE_LOCK:
        for name, section in SNAPSHOT_SECTIONS.items():
            section.clear()
            section.update(snapshot[name])

    return jsonify(restored=True)


app.register_blueprint(admin_api)


@app.get("/admin")
def admin():
    return render_template("admin.html")


@app.route("/")
def index():
    with STATE_LOCK:
        return render_template("index.html", state=STATE)


if __name__ == "__main__":
    app.run()
