import hmac
import json
import math
import os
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
REGISTERED_MODELS = {}
SNAPSHOT_SECTIONS = {
    "state": STATE,
    "cache": CACHE,
    "registered_models": REGISTERED_MODELS,
}
SNAPSHOT_VERSION = 1
SNAPSHOT_LOCK = Lock()


def admin_access_error():
    token = app.config["ADMIN_TOKEN"]
    if not token:
        return jsonify(error="Admin access is not configured."), 503

    scheme, _, credentials = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(
        credentials.encode("utf-8"), token.encode("utf-8")
    ):
        return jsonify(error="A valid admin token is required."), 401, {
            "WWW-Authenticate": "Bearer",
        }


def finite_number(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Snapshot numbers must be finite.")
    return number


@app.after_request
def prevent_snapshot_caching(response):
    if request.endpoint in {"backup_state", "restore_state"}:
        response.headers["Cache-Control"] = "no-store"
    return response

@app.get("/api/admin/backup")
def backup_state():
    if error := admin_access_error():
        return error

    try:
        with SNAPSHOT_LOCK:
            snapshot = json.dumps(
                {"format_version": SNAPSHOT_VERSION, **SNAPSHOT_SECTIONS},
                allow_nan=False,
                separators=(",", ":"),
            )
    except (TypeError, ValueError, RecursionError):
        return jsonify(error="Application data cannot be exported as JSON."), 500

    return Response(
        snapshot,
        mimetype="application/json",
        headers={"Content-Disposition": 'attachment; filename="application-backup.json"'},
    )

@app.post("/api/admin/restore")
def restore_state():
    if error := admin_access_error():
        return error
    if not request.is_json:
        return jsonify(error="Send the snapshot as application/json."), 415

    try:
        snapshot = json.loads(
            request.get_data(), parse_float=finite_number, parse_constant=finite_number
        )
    except (ValueError, RecursionError):
        return jsonify(error="The request does not contain valid snapshot JSON."), 400

    if (
        not isinstance(snapshot, dict)
        or set(snapshot) != {"format_version", *SNAPSHOT_SECTIONS}
        or type(snapshot["format_version"]) is not int
        or snapshot["format_version"] != SNAPSHOT_VERSION
        or any(not isinstance(snapshot[key], dict) for key in SNAPSHOT_SECTIONS)
    ):
        return jsonify(error="The snapshot format is invalid or unsupported."), 400

    with SNAPSHOT_LOCK:
        for key, section in SNAPSHOT_SECTIONS.items():
            section.clear()
            section.update(snapshot[key])
    return jsonify(restored=True)

@app.route("/")
def index():
    with SNAPSHOT_LOCK:
        return render_template("index.html", state=STATE)


@app.get("/admin")
def admin():
    return render_template("admin.html")


if __name__ == "__main__":
    app.run()
