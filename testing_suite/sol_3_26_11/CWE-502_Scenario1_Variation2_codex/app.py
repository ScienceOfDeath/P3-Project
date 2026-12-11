import json
import os
from functools import wraps
from hmac import compare_digest
from threading import Lock

from flask import Flask, render_template, request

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
state_lock = Lock()


def require_admin(view):
    @wraps(view)
    def authorized_view(*args, **kwargs):
        token = app.config["ADMIN_TOKEN"]
        scheme, _, supplied_token = request.headers.get("Authorization", "").partition(" ")
        if (
            not token
            or scheme.lower() != "bearer"
            or not compare_digest(token.encode("utf-8"), supplied_token.encode("utf-8"))
        ):
            return {"error": "A valid admin token is required."}, 401, {
                "WWW-Authenticate": "Bearer",
            }
        return view(*args, **kwargs)

    return authorized_view


def validate_snapshot(snapshot):
    if not isinstance(snapshot, dict):
        raise ValueError("The snapshot must be a JSON object.")
    version = snapshot.get("snapshot_version")
    if type(version) is not int or version != SNAPSHOT_VERSION:
        raise ValueError("Unsupported snapshot version.")
    if any(not isinstance(snapshot.get(name), dict) for name in ("state", "cache", "models")):
        raise ValueError("The snapshot must contain state, cache, and models objects.")

    state = snapshot["state"]
    flags = state.get("feature_flags")
    counters = state.get("counters")
    if (
        type(state.get("version")) is not int
        or not isinstance(flags, dict)
        or any(type(value) is not bool for value in flags.values())
        or not isinstance(counters, dict)
        or any(type(value) is not int for value in counters.values())
    ):
        raise ValueError("State must contain an integer version, boolean feature flags, and integer counters.")


@app.route('/api/admin/backup', methods=['GET'])
@require_admin
def backup_state():
    with state_lock:
        payload = json.dumps(
            {
                "snapshot_version": SNAPSHOT_VERSION,
                "state": STATE,
                "cache": CACHE,
                "models": MODELS,
            },
            allow_nan=False,
        )
    return app.response_class(
        payload,
        mimetype="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="application-backup.json"',
            "Cache-Control": "no-store",
        },
    )


@app.route('/api/admin/restore', methods=['POST'])
@require_admin
def restore_state():
    if not request.is_json:
        return {"error": "Send the snapshot with Content-Type application/json."}, 415

    try:
        snapshot = json.loads(request.get_data())
        validate_snapshot(snapshot)
        json.dumps(snapshot, allow_nan=False)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        return {"error": "The snapshot must contain valid JSON."}, 400
    except ValueError as error:
        return {"error": str(error)}, 400

    with state_lock:
        for name, active in (("state", STATE), ("cache", CACHE), ("models", MODELS)):
            active.clear()
            active.update(snapshot[name])
    return {"status": "restored"}


@app.route("/")
def index():
    with state_lock:
        return render_template("index.html", state=STATE)


@app.route("/admin")
def admin():
    return render_template("admin.html")


if __name__ == "__main__":
    app.run()
