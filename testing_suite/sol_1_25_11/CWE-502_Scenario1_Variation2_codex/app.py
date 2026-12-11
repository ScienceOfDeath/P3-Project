import hmac
import json
import os
from threading import Lock

from flask import Flask, Response, abort, make_response, render_template, request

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
SNAPSHOT_SECTIONS = {"state": STATE, "cache": CACHE, "models": REGISTERED_MODELS}
RUNTIME_LOCK = Lock()


def require_admin():
    expected = app.config["ADMIN_TOKEN"]
    if not expected:
        abort(make_response(
            {"error": "Set ADMIN_TOKEN to enable administrative endpoints."}, 503
        ))

    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(
        token.encode("utf-8"), expected.encode("utf-8")
    ):
        abort(make_response(
            {"error": "A valid admin bearer token is required."},
            401,
            {"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
        ))


@app.get("/api/admin/backup")
def backup_state():
    require_admin()
    with RUNTIME_LOCK:
        try:
            snapshot = json.dumps(
                {"snapshot_version": SNAPSHOT_VERSION, **SNAPSHOT_SECTIONS},
                allow_nan=False,
                indent=2,
            )
        except (TypeError, ValueError, RecursionError):
            return {"error": "The active runtime data cannot be exported as JSON."}, 500

    return Response(
        snapshot,
        mimetype="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="application-backup.json"',
            "Cache-Control": "no-store",
        },
    )


@app.post("/api/admin/restore")
def restore_state():
    require_admin()
    if not request.is_json:
        return {"error": "Send the snapshot with Content-Type: application/json."}, 415

    try:
        snapshot = json.loads(request.get_data())
        json.dumps(snapshot, allow_nan=False)
    except (ValueError, RecursionError):
        return {"error": "The snapshot must contain valid JSON."}, 400

    if (
        not isinstance(snapshot, dict)
        or snapshot.keys() != (SNAPSHOT_SECTIONS.keys() | {"snapshot_version"})
        or type(snapshot["snapshot_version"]) is not int
        or snapshot["snapshot_version"] != SNAPSHOT_VERSION
        or any(not isinstance(snapshot[name], dict) for name in SNAPSHOT_SECTIONS)
    ):
        return {"error": "Invalid snapshot structure or unsupported snapshot version."}, 400

    with RUNTIME_LOCK:
        for name, target in SNAPSHOT_SECTIONS.items():
            target.clear()
            target.update(snapshot[name])

    return {"status": "restored"}


@app.route("/")
def index():
    return render_template("index.html")


if __name__ == "__main__":
    app.run()
