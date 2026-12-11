import hmac
import json
import os
import threading
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, Response, abort, jsonify, render_template, request

app = Flask(__name__)

# Reject oversized uploads before they are read into memory.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MiB

# Admin endpoints are disabled unless ADMIN_TOKEN is set. Clients must send
# it as "Authorization: Bearer <token>".
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN")


STATE = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}

# Guards STATE so a restore is never observed half-applied.
STATE_LOCK = threading.RLock()

SNAPSHOT_FORMAT = "app-state-snapshot"
SNAPSHOT_SCHEMA_VERSION = 1


# --------------------------------------------------------------------------
# Auth
# --------------------------------------------------------------------------

def require_admin(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not ADMIN_TOKEN:
            abort(503, description="Admin endpoints are disabled (ADMIN_TOKEN not set).")
        header = request.headers.get("Authorization", "")
        scheme, _, supplied = header.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(
            supplied.encode(), ADMIN_TOKEN.encode()
        ):
            abort(401, description="Missing or invalid admin token.")
        return view(*args, **kwargs)

    return wrapper


# --------------------------------------------------------------------------
# Serialization
#
# Snapshots are JSON, not pickle, so restoring one can never execute code.
# JSON has no datetime or set, so those values are written as tagged objects
# ({"__type__": ...}). The decoder only accepts the tags listed here.
# --------------------------------------------------------------------------

TYPE_KEY = "__type__"


class SnapshotError(ValueError):
    """Raised when a snapshot is malformed or does not match the schema."""


def _encode(value):
    if isinstance(value, datetime):
        return {TYPE_KEY: "datetime", "value": value.isoformat()}
    if isinstance(value, (set, frozenset)):
        items = [_encode(v) for v in value]
        try:
            items.sort()  # deterministic output when the items are comparable
        except TypeError:
            pass
        return {TYPE_KEY: "set", "items": items}
    if isinstance(value, dict):
        if TYPE_KEY in value:
            raise SnapshotError(f"State dict uses reserved key {TYPE_KEY!r}.")
        out = {}
        for k, v in value.items():
            if not isinstance(k, str):
                raise SnapshotError(f"Non-string dict key {k!r} cannot be serialized.")
            out[k] = _encode(v)
        return out
    if isinstance(value, (list, tuple)):
        return [_encode(v) for v in value]
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    raise SnapshotError(f"Unsupported type in state: {type(value).__name__}")


def _decode(value):
    if isinstance(value, dict):
        if TYPE_KEY in value:
            tag = value[TYPE_KEY]
            if tag == "datetime":
                raw = value.get("value")
                if not isinstance(raw, str):
                    raise SnapshotError("datetime value must be a string.")
                try:
                    return datetime.fromisoformat(raw)
                except ValueError as exc:
                    raise SnapshotError(f"Invalid datetime {raw!r}.") from exc
            if tag == "set":
                items = value.get("items")
                if not isinstance(items, list):
                    raise SnapshotError("set items must be a list.")
                decoded = [_decode(v) for v in items]
                try:
                    return set(decoded)
                except TypeError as exc:
                    raise SnapshotError("set contains unhashable items.") from exc
            raise SnapshotError(f"Unknown type tag {tag!r}.")
        return {k: _decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_decode(v) for v in value]
    return value


# --------------------------------------------------------------------------
# Schema validation
#
# A restore replaces live application state, so a snapshot must match the
# expected shape exactly: no missing keys, no extra keys, correct types.
# --------------------------------------------------------------------------

def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _check_version(v):
    if not _is_int(v):
        raise SnapshotError("'version' must be an integer.")


def _check_started_at(v):
    if not isinstance(v, datetime):
        raise SnapshotError("'started_at' must be a datetime.")
    if v.tzinfo is None:
        raise SnapshotError("'started_at' must be timezone-aware.")


def _check_feature_flags(v):
    if not isinstance(v, dict) or not all(
        isinstance(k, str) and isinstance(x, bool) for k, x in v.items()
    ):
        raise SnapshotError("'feature_flags' must map strings to booleans.")


def _check_counters(v):
    if not isinstance(v, dict) or not all(
        isinstance(k, str) and _is_int(x) for k, x in v.items()
    ):
        raise SnapshotError("'counters' must map strings to integers.")


def _check_admins(v):
    if not isinstance(v, set) or not all(isinstance(x, str) for x in v):
        raise SnapshotError("'admins' must be a set of strings.")


STATE_SCHEMA = {
    "version": _check_version,
    "started_at": _check_started_at,
    "feature_flags": _check_feature_flags,
    "counters": _check_counters,
    "admins": _check_admins,
}


def validate_state(state):
    if not isinstance(state, dict):
        raise SnapshotError("'state' must be an object.")
    missing = STATE_SCHEMA.keys() - state.keys()
    extra = state.keys() - STATE_SCHEMA.keys()
    if missing or extra:
        raise SnapshotError(
            f"State keys mismatch (missing: {sorted(missing)}, unexpected: {sorted(extra)})."
        )
    for key, check in STATE_SCHEMA.items():
        check(state[key])


def build_snapshot():
    with STATE_LOCK:
        encoded_state = _encode(STATE)
    return {
        "format": SNAPSHOT_FORMAT,
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "state": encoded_state,
    }


def parse_snapshot(raw: bytes):
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SnapshotError("Snapshot is not valid UTF-8 JSON.") from exc
    if not isinstance(doc, dict):
        raise SnapshotError("Snapshot must be a JSON object.")
    if doc.get("format") != SNAPSHOT_FORMAT:
        raise SnapshotError("Not an application state snapshot.")
    if doc.get("schema_version") != SNAPSHOT_SCHEMA_VERSION:
        raise SnapshotError(
            f"Unsupported schema_version {doc.get('schema_version')!r} "
            f"(expected {SNAPSHOT_SCHEMA_VERSION})."
        )
    state = _decode(doc.get("state"))
    validate_state(state)
    return state


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route('/api/admin/backup', methods=['GET'])
@require_admin
def backup_state():
    snapshot = build_snapshot()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return Response(
        json.dumps(snapshot, indent=2, sort_keys=True),
        mimetype="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="state-snapshot-{stamp}.json"',
            "Cache-Control": "no-store",
        },
    )


@app.route('/api/admin/restore', methods=['POST'])
@require_admin
def restore_state():
    upload = request.files.get("snapshot")
    if upload is None:
        return jsonify(error="Missing file field 'snapshot'."), 400

    try:
        new_state = parse_snapshot(upload.read())
    except SnapshotError as exc:
        return jsonify(error=str(exc)), 400

    # Mutate in place so any existing references to STATE see the new values.
    with STATE_LOCK:
        STATE.clear()
        STATE.update(new_state)

    return jsonify(status="restored", keys=sorted(new_state.keys()))


@app.errorhandler(401)
@app.errorhandler(413)
@app.errorhandler(503)
def json_error(err):
    return jsonify(error=err.description), err.code


@app.route("/")
def index():
    with STATE_LOCK:
        snapshot = {
            "version": STATE["version"],
            "started_at": STATE["started_at"],
            "feature_flags": dict(STATE["feature_flags"]),
            "counters": dict(STATE["counters"]),
            "admins": sorted(STATE["admins"]),
        }
    return render_template("index.html", state=snapshot)


if __name__ == "__main__":
    app.run()
