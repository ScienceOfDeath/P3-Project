import copy
import hmac
import json
import os
import threading
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, abort, jsonify, render_template, request

app = Flask(__name__)

# Reject oversized uploads before they are read into memory.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MiB

# Admin endpoints are disabled unless a token is configured.
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")

SNAPSHOT_FORMAT = "app-state-snapshot"
SNAPSHOT_SCHEMA_VERSION = 1

MAX_ENTRIES = 1000
MAX_KEY_LENGTH = 100

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

# Guards every read/write of STATE so a backup never sees a half-restored state.
STATE_LOCK = threading.Lock()


# --------------------------------------------------------------------------- #
# Auth
# --------------------------------------------------------------------------- #
def require_admin(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not ADMIN_TOKEN:
            abort(503, description="Admin API is disabled: ADMIN_TOKEN is not set.")
        header = request.headers.get("Authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(
            token.encode(), ADMIN_TOKEN.encode()
        ):
            abort(401, description="Missing or invalid admin token.")
        return view(*args, **kwargs)

    return wrapper


# --------------------------------------------------------------------------- #
# Snapshot validation
# --------------------------------------------------------------------------- #
class SnapshotError(ValueError):
    pass


def _is_int(value):
    # bool is a subclass of int in Python; don't accept True/False as numbers.
    return type(value) is int


def _validate_mapping(name, value, value_check, value_desc):
    if not isinstance(value, dict):
        raise SnapshotError(f"state.{name} must be an object")
    if len(value) > MAX_ENTRIES:
        raise SnapshotError(f"state.{name} has more than {MAX_ENTRIES} entries")
    for key, item in value.items():
        if not key or len(key) > MAX_KEY_LENGTH:
            raise SnapshotError(
                f"state.{name} keys must be 1-{MAX_KEY_LENGTH} characters"
            )
        if not value_check(item):
            raise SnapshotError(f"state.{name}[{key!r}] must be {value_desc}")


def validate_snapshot(snapshot):
    """Validate a parsed snapshot and return a clean copy of its state.

    Only known keys with the expected types are accepted, so a restore can
    never inject unexpected structure into the running application.
    """
    if not isinstance(snapshot, dict):
        raise SnapshotError("snapshot must be a JSON object")
    if snapshot.get("format") != SNAPSHOT_FORMAT:
        raise SnapshotError(f"format must be {SNAPSHOT_FORMAT!r}")
    if snapshot.get("schema_version") != SNAPSHOT_SCHEMA_VERSION:
        raise SnapshotError(
            f"unsupported schema_version (expected {SNAPSHOT_SCHEMA_VERSION})"
        )

    state = snapshot.get("state")
    if not isinstance(state, dict):
        raise SnapshotError("state must be an object")

    expected = {"version", "feature_flags", "counters"}
    if set(state) != expected:
        missing = sorted(expected - set(state))
        extra = sorted(set(state) - expected)
        raise SnapshotError(f"state keys mismatch (missing={missing}, unexpected={extra})")

    if not _is_int(state["version"]) or state["version"] < 1:
        raise SnapshotError("state.version must be a positive integer")

    _validate_mapping(
        "feature_flags", state["feature_flags"],
        lambda v: isinstance(v, bool), "true or false",
    )
    _validate_mapping(
        "counters", state["counters"],
        lambda v: _is_int(v) and v >= 0, "a non-negative integer",
    )

    return copy.deepcopy(state)


def _read_snapshot_payload():
    """Accept either a raw JSON body or a multipart upload in field 'snapshot'."""
    if "snapshot" in request.files:
        raw = request.files["snapshot"].read()
    else:
        raw = request.get_data()
    if not raw:
        raise SnapshotError("empty request body")
    try:
        # json.loads only -- never pickle/yaml.load on client-supplied data.
        return json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SnapshotError(f"invalid JSON: {exc}") from None


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
@app.route("/api/admin/backup", methods=["GET"])
@require_admin
def backup_state():
    with STATE_LOCK:
        state = copy.deepcopy(STATE)

    created_at = datetime.now(timezone.utc)
    snapshot = {
        "format": SNAPSHOT_FORMAT,
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "created_at": created_at.isoformat(),
        "state": state,
    }
    filename = f"backup-{created_at.strftime('%Y%m%dT%H%M%SZ')}.json"

    response = app.response_class(
        json.dumps(snapshot, indent=2, sort_keys=True),
        mimetype="application/json",
    )
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/api/admin/restore", methods=["POST"])
@require_admin
def restore_state():
    try:
        new_state = validate_snapshot(_read_snapshot_payload())
    except SnapshotError as exc:
        return jsonify(error=str(exc)), 400

    # Mutate in place so any existing references to STATE see the new values.
    with STATE_LOCK:
        STATE.clear()
        STATE.update(new_state)
        restored = copy.deepcopy(STATE)

    app.logger.warning("Application state restored from snapshot by %s", request.remote_addr)
    return jsonify(status="restored", state=restored)


@app.errorhandler(400)
@app.errorhandler(401)
@app.errorhandler(413)
@app.errorhandler(503)
def api_error(err):
    if request.path.startswith("/api/"):
        return jsonify(error=err.description), err.code
    return err


@app.route("/")
def index():
    with STATE_LOCK:
        state = copy.deepcopy(STATE)
    return render_template("index.html", state=state)


@app.route("/admin")
def admin():
    # The page itself holds no secrets; every action it performs requires the token.
    return render_template("admin.html")


if __name__ == "__main__":
    app.run()
