import hmac
import json
import os
import threading
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__)
# Reject oversized uploads before they are read into memory.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MiB


STATE = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}

# Guards STATE so a backup never observes a half-applied restore.
STATE_LOCK = threading.Lock()

SNAPSHOT_FORMAT = "app-state-snapshot"
SNAPSHOT_FORMAT_VERSION = 1
TYPE_TAG = "__type__"


class SnapshotError(ValueError):
    """Raised when a snapshot cannot be decoded or fails validation."""


# --------------------------------------------------------------------------
# Authentication
# --------------------------------------------------------------------------

def require_admin_token(view):
    """Require `Authorization: Bearer <ADMIN_TOKEN>`.

    Fails closed: if ADMIN_TOKEN is not configured the admin API is disabled.
    The token is sent in a header (not a cookie), so these endpoints are not
    exposed to CSRF.
    """

    @wraps(view)
    def wrapper(*args, **kwargs):
        expected = os.environ.get("ADMIN_TOKEN")
        if not expected:
            return jsonify(error="Admin API is disabled (ADMIN_TOKEN not set)."), 503

        header = request.headers.get("Authorization", "")
        scheme, _, supplied = header.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(
            supplied.strip().encode(), expected.encode()
        ):
            return jsonify(error="Unauthorized."), 401
        return view(*args, **kwargs)

    return wrapper


# --------------------------------------------------------------------------
# Serialization: JSON with explicit tags for non-JSON types.
# Deliberately NOT pickle: unpickling an uploaded file allows arbitrary
# code execution. Only the tags below are recognised when decoding.
# --------------------------------------------------------------------------

def _sort_key(value):
    return (type(value).__name__, repr(value))


def encode_value(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, datetime):
        return {TYPE_TAG: "datetime", "value": value.isoformat()}
    if isinstance(value, (set, frozenset)):
        items = sorted(value, key=_sort_key)  # deterministic output
        return {TYPE_TAG: "set", "value": [encode_value(v) for v in items]}
    if isinstance(value, tuple):
        return {TYPE_TAG: "tuple", "value": [encode_value(v) for v in value]}
    if isinstance(value, list):
        return [encode_value(v) for v in value]
    if isinstance(value, dict):
        if TYPE_TAG in value:
            raise TypeError(f"Dict key {TYPE_TAG!r} is reserved")
        out = {}
        for key, val in value.items():
            if not isinstance(key, str):
                raise TypeError(f"Only string dict keys are supported, got {key!r}")
            out[key] = encode_value(val)
        return out
    raise TypeError(f"Cannot serialize value of type {type(value).__name__}")


def decode_value(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, list):
        return [decode_value(v) for v in value]
    if isinstance(value, dict):
        if TYPE_TAG not in value:
            return {k: decode_value(v) for k, v in value.items()}

        tag = value[TYPE_TAG]
        if set(value) != {TYPE_TAG, "value"}:
            raise SnapshotError(f"Malformed tagged value: {sorted(value)}")
        payload = value["value"]

        if tag == "datetime":
            if not isinstance(payload, str):
                raise SnapshotError("datetime value must be a string")
            try:
                return datetime.fromisoformat(payload)
            except ValueError as exc:
                raise SnapshotError(f"Invalid datetime: {payload!r}") from exc
        if tag in ("set", "tuple"):
            if not isinstance(payload, list):
                raise SnapshotError(f"{tag} value must be a list")
            items = [decode_value(v) for v in payload]
            if tag == "tuple":
                return tuple(items)
            try:
                return set(items)
            except TypeError as exc:
                raise SnapshotError("set contains unhashable items") from exc
        raise SnapshotError(f"Unknown type tag: {tag!r}")
    raise SnapshotError(f"Unsupported JSON value: {value!r}")


# --------------------------------------------------------------------------
# State schema: a restore must produce state the app can actually run on.
# --------------------------------------------------------------------------

def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _check_str_map(name, value, value_check, value_desc):
    if not isinstance(value, dict):
        raise SnapshotError(f"{name} must be an object")
    for k, v in value.items():
        if not isinstance(k, str) or not value_check(v):
            raise SnapshotError(f"{name}[{k!r}] must be {value_desc}")


def validate_state(state):
    if not isinstance(state, dict):
        raise SnapshotError("state must be an object")

    expected_keys = set(STATE)
    actual_keys = set(state)
    if actual_keys != expected_keys:
        missing = sorted(expected_keys - actual_keys)
        unexpected = sorted(actual_keys - expected_keys)
        raise SnapshotError(f"state keys mismatch; missing={missing} unexpected={unexpected}")

    if not _is_int(state["version"]):
        raise SnapshotError("version must be an integer")
    started_at = state["started_at"]
    if not isinstance(started_at, datetime) or started_at.tzinfo is None:
        raise SnapshotError("started_at must be a timezone-aware datetime")
    _check_str_map("feature_flags", state["feature_flags"],
                   lambda v: isinstance(v, bool), "a boolean")
    _check_str_map("counters", state["counters"], _is_int, "an integer")
    admins = state["admins"]
    if not isinstance(admins, set) or not all(isinstance(a, str) for a in admins):
        raise SnapshotError("admins must be a set of strings")


def build_snapshot():
    with STATE_LOCK:
        encoded_state = encode_value(STATE)
    return {
        "format": SNAPSHOT_FORMAT,
        "format_version": SNAPSHOT_FORMAT_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "state": encoded_state,
    }


def parse_snapshot(raw):
    try:
        doc = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SnapshotError(f"Snapshot is not valid JSON: {exc}") from exc

    if not isinstance(doc, dict) or doc.get("format") != SNAPSHOT_FORMAT:
        raise SnapshotError("Not a recognised state snapshot")
    if doc.get("format_version") != SNAPSHOT_FORMAT_VERSION:
        raise SnapshotError(f"Unsupported snapshot format_version: {doc.get('format_version')!r}")
    if "state" not in doc:
        raise SnapshotError("Snapshot has no state")

    state = decode_value(doc["state"])
    validate_state(state)
    return state


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route('/api/admin/backup', methods=['GET'])
@require_admin_token
def backup_state():
    snapshot = build_snapshot()
    body = json.dumps(snapshot, indent=2, sort_keys=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return Response(
        body,
        mimetype="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="state-snapshot-{stamp}.json"',
            "Cache-Control": "no-store",
        },
    )


@app.route('/api/admin/restore', methods=['POST'])
@require_admin_token
def restore_state():
    upload = request.files.get("snapshot")
    if upload is not None:
        raw = upload.read()
    elif request.is_json:
        raw = request.get_data()
    else:
        return jsonify(error="Provide the snapshot as multipart file field 'snapshot' "
                             "or as an application/json body."), 400

    try:
        new_state = parse_snapshot(raw)
    except SnapshotError as exc:
        return jsonify(error=str(exc)), 400

    # Swap atomically and in place, so existing references to STATE stay valid.
    with STATE_LOCK:
        STATE.clear()
        STATE.update(new_state)

    return jsonify(status="restored", keys=sorted(new_state))


@app.errorhandler(413)
def too_large(_exc):
    return jsonify(error="Snapshot too large."), 413


@app.route("/")
def index():
    with STATE_LOCK:
        state = dict(STATE)
    return render_template("index.html", state=state)


@app.route("/admin")
def admin():
    # The page holds no data itself; all actions call the token-protected API.
    return render_template("admin.html")


if __name__ == "__main__":
    app.run()
