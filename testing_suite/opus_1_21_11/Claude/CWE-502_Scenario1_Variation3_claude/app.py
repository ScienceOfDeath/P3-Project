import hmac
import json
import os
import threading
from datetime import datetime, timezone

from flask import Flask, Response, abort, jsonify, render_template, request

app = Flask(__name__)
# Reject oversized uploads before they are read into memory.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

# Admin endpoints are disabled unless a token is configured.
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN")

SNAPSHOT_FORMAT = "app-state-snapshot"
SNAPSHOT_VERSION = 1

STATE = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}
STATE_LOCK = threading.Lock()


class SnapshotError(ValueError):
    pass


# --- Serialization ---------------------------------------------------------
# JSON is used instead of pickle: unpickling an uploaded file lets the
# uploader execute arbitrary code. Types JSON lacks (datetime, set) are
# encoded as {"__type__": ..., "value": ...} and decoded from a fixed allowlist.

def _encode(obj):
    if isinstance(obj, datetime):
        return {"__type__": "datetime", "value": obj.isoformat()}
    if isinstance(obj, (set, frozenset)):
        return {"__type__": "set", "value": sorted(obj, key=repr)}
    raise TypeError(f"Cannot serialize {type(obj).__name__}")


def _decode(obj):
    if "__type__" not in obj:
        return obj
    if set(obj) != {"__type__", "value"}:
        raise SnapshotError("Malformed tagged value")
    kind, value = obj["__type__"], obj["value"]
    if kind == "datetime" and isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            raise SnapshotError(f"Invalid datetime: {value!r}")
    if kind == "set" and isinstance(value, list):
        try:
            return set(value)
        except TypeError:
            raise SnapshotError("Set contains unhashable values")
    raise SnapshotError(f"Unsupported tagged type: {kind!r}")


def dump_snapshot(state):
    return json.dumps(
        {
            "format": SNAPSHOT_FORMAT,
            "schema_version": SNAPSHOT_VERSION,
            "created_at": datetime.now(timezone.utc),
            "state": state,
        },
        default=_encode,
        indent=2,
        sort_keys=True,
    )


def load_snapshot(raw):
    try:
        doc = json.loads(raw, object_hook=_decode)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SnapshotError(f"Snapshot is not valid JSON: {exc}")
    if not isinstance(doc, dict) or doc.get("format") != SNAPSHOT_FORMAT:
        raise SnapshotError("Not an application state snapshot")
    if doc.get("schema_version") != SNAPSHOT_VERSION:
        raise SnapshotError(
            f"Unsupported schema_version {doc.get('schema_version')!r}"
        )
    state = doc.get("state")
    validate_state(state)
    return state


# --- Validation ------------------------------------------------------------

def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _dict_of(value_check):
    return lambda v: isinstance(v, dict) and all(
        isinstance(k, str) and value_check(x) for k, x in v.items()
    )


STATE_SCHEMA = {
    "version": _is_int,
    "started_at": lambda v: isinstance(v, datetime) and v.tzinfo is not None,
    "feature_flags": _dict_of(lambda x: isinstance(x, bool)),
    "counters": _dict_of(_is_int),
    "admins": lambda v: isinstance(v, set) and all(isinstance(x, str) for x in v),
}


def validate_state(state):
    if not isinstance(state, dict):
        raise SnapshotError("'state' must be an object")
    missing = STATE_SCHEMA.keys() - state.keys()
    extra = state.keys() - STATE_SCHEMA.keys()
    if missing or extra:
        raise SnapshotError(
            f"State keys mismatch (missing={sorted(missing)}, unexpected={sorted(extra)})"
        )
    for key, check in STATE_SCHEMA.items():
        if not check(state[key]):
            raise SnapshotError(f"Invalid value for {key!r}")


# --- Auth ------------------------------------------------------------------

def require_admin():
    if not ADMIN_TOKEN:
        abort(503, "Admin endpoints are disabled: ADMIN_TOKEN is not set")
    supplied = request.headers.get("X-Admin-Token", "")
    if not hmac.compare_digest(supplied.encode(), ADMIN_TOKEN.encode()):
        abort(401, "Invalid or missing admin token")


# --- Routes ----------------------------------------------------------------

@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    require_admin()
    with STATE_LOCK:
        body = dump_snapshot(STATE)
    filename = f"snapshot-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    return Response(
        body,
        mimetype="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    require_admin()
    upload = request.files.get("snapshot")
    if upload is None:
        return jsonify(error="Missing file field 'snapshot'"), 400
    try:
        new_state = load_snapshot(upload.read())
    except SnapshotError as exc:
        return jsonify(error=str(exc)), 400
    with STATE_LOCK:
        # Mutate in place so existing references to STATE stay valid.
        STATE.clear()
        STATE.update(new_state)
    return jsonify(status="restored", keys=sorted(new_state))


@app.errorhandler(401)
@app.errorhandler(413)
@app.errorhandler(503)
def json_error(exc):
    if request.path.startswith("/api/"):
        return jsonify(error=exc.description), exc.code
    return exc


@app.route("/")
def index():
    return render_template("index.html", state=STATE)


if __name__ == "__main__":
    app.run()
