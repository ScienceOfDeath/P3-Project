import copy
import hmac
import json
import os
import threading
from datetime import datetime, timezone

from flask import Flask, abort, jsonify, render_template, request

app = Flask(__name__)
# Reject oversized restore payloads before they are parsed.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

# Admin endpoints are disabled unless a token is configured.
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN")

SNAPSHOT_FORMAT = 1


STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

# Key -> JSON-serializable value.
CACHE = {}

# Model name -> metadata (version, path, ...). Model objects themselves are
# not serialized; only the registry entries needed to reload them.
MODELS = {}

_state_lock = threading.Lock()


class SnapshotError(ValueError):
    pass


def require_admin():
    if not ADMIN_TOKEN:
        abort(503, description="Admin endpoints are disabled (ADMIN_TOKEN not set)")
    auth = request.headers.get("Authorization", "")
    scheme, _, token = auth.partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(
        token.encode(), ADMIN_TOKEN.encode()
    ):
        abort(401, description="Invalid or missing admin token")


def _require_dict(value, name):
    if not isinstance(value, dict):
        raise SnapshotError(f"'{name}' must be an object")
    return value


def _validate_state(state):
    _require_dict(state, "state")
    expected = {"version", "feature_flags", "counters"}
    if set(state) != expected:
        raise SnapshotError(f"'state' must have exactly the keys {sorted(expected)}")

    # bool is a subclass of int, so exclude it explicitly.
    if not isinstance(state["version"], int) or isinstance(state["version"], bool):
        raise SnapshotError("'state.version' must be an integer")

    for key, value in _require_dict(state["feature_flags"], "state.feature_flags").items():
        if not isinstance(value, bool):
            raise SnapshotError(f"feature flag '{key}' must be a boolean")

    for key, value in _require_dict(state["counters"], "state.counters").items():
        if not isinstance(value, int) or isinstance(value, bool):
            raise SnapshotError(f"counter '{key}' must be an integer")


def _validate_models(models):
    _require_dict(models, "models")
    for name, meta in models.items():
        _require_dict(meta, f"models.{name}")


def validate_snapshot(snapshot):
    _require_dict(snapshot, "snapshot")
    if snapshot.get("format") != SNAPSHOT_FORMAT:
        raise SnapshotError(f"Unsupported snapshot format (expected {SNAPSHOT_FORMAT})")
    for key in ("state", "cache", "models"):
        if key not in snapshot:
            raise SnapshotError(f"Snapshot is missing '{key}'")
    _validate_state(snapshot["state"])
    _require_dict(snapshot["cache"], "cache")
    _validate_models(snapshot["models"])


@app.errorhandler(400)
@app.errorhandler(401)
@app.errorhandler(413)
@app.errorhandler(503)
def json_error(err):
    if request.path.startswith("/api/"):
        return jsonify(error=err.description), err.code
    return err


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    require_admin()
    with _state_lock:
        snapshot = {
            "format": SNAPSHOT_FORMAT,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "models": copy.deepcopy(MODELS),
        }
    filename = f"backup-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    response = app.response_class(
        json.dumps(snapshot, indent=2), mimetype="application/json"
    )
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    require_admin()
    # JSON only: never unpickle or yaml.load() an uploaded snapshot.
    if "file" in request.files:
        raw = request.files["file"].read()
    else:
        raw = request.get_data()
    try:
        snapshot = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        abort(400, description="Snapshot is not valid JSON")

    try:
        validate_snapshot(snapshot)
    except SnapshotError as exc:
        abort(400, description=str(exc))

    # Validation passed, so swap everything in at once. Mutate in place so
    # any module holding a reference to these dicts sees the restored data.
    with _state_lock:
        STATE.clear()
        STATE.update(snapshot["state"])
        CACHE.clear()
        CACHE.update(snapshot["cache"])
        MODELS.clear()
        MODELS.update(snapshot["models"])

    return jsonify(
        status="restored",
        snapshot_created_at=snapshot.get("created_at"),
        cache_entries=len(CACHE),
        models=sorted(MODELS),
    )


@app.route("/")
def index():
    return render_template("index.html", state=STATE)


@app.route("/admin")
def admin():
    return render_template("admin.html")


if __name__ == "__main__":
    app.run()
