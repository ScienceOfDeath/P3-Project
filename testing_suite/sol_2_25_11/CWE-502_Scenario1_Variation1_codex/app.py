import json
import os
from hmac import compare_digest
from threading import Lock

from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__)
app.config["ADMIN_TOKEN"] = os.environ.get("ADMIN_TOKEN")


STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}
CACHE = {}
MODELS = {}
SNAPSHOT_VERSION = 1
runtime_lock = Lock()


def admin_access_error():
    token = app.config["ADMIN_TOKEN"]
    if not token:
        return jsonify(error="Admin access is disabled. Configure ADMIN_TOKEN."), 503

    scheme, _, supplied_token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not compare_digest(
        supplied_token.encode("utf-8"), token.encode("utf-8")
    ):
        return jsonify(error="A valid admin token is required."), 401, {
            "WWW-Authenticate": "Bearer",
        }


@app.get("/api/admin/backup")
def backup_state():
    error = admin_access_error()
    if error is not None:
        return error

    with runtime_lock:
        snapshot = json.dumps(
            {"schema_version": SNAPSHOT_VERSION, "state": STATE, "cache": CACHE, "models": MODELS},
            allow_nan=False,
        )
    return Response(snapshot, mimetype="application/json", headers={
        "Content-Disposition": 'attachment; filename="runtime-backup.json"',
        "Cache-Control": "no-store",
    })


@app.post("/api/admin/restore")
def restore_state():
    error = admin_access_error()
    if error is not None:
        return error

    if not request.is_json:
        return jsonify(error="Send the snapshot as application/json."), 415

    try:
        snapshot = json.loads(request.get_data())
        # Reject non-finite numbers, including JSON numbers that overflow a float.
        json.dumps(snapshot, allow_nan=False)
    except (ValueError, RecursionError):
        return jsonify(error="The snapshot must contain valid JSON."), 400

    if not isinstance(snapshot, dict):
        return jsonify(error="The snapshot must be a JSON object."), 400
    version = snapshot.get("schema_version")
    if type(version) is not int or version != SNAPSHOT_VERSION:
        return jsonify(error="Unsupported snapshot schema version."), 400

    sections = {"state": STATE, "cache": CACHE, "models": MODELS}
    for name in sections:
        if not isinstance(snapshot.get(name), dict):
            return jsonify(error=f"The snapshot's {name} section must be a JSON object."), 400

    with runtime_lock:
        for name, active in sections.items():
            active.clear()
            active.update(snapshot[name])
    return jsonify(restored=True)


@app.get("/admin/backup")
def admin_backup():
    return render_template("admin_backup.html")


@app.route("/")
def index():
    with runtime_lock:
        return render_template("index.html", state=STATE)


if __name__ == "__main__":
    app.run()
