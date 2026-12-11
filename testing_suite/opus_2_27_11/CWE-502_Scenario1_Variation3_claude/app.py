import hmac
import json
import os
import threading
from datetime import datetime, timezone

from flask import Flask, Response, abort, jsonify, render_template, request

app = Flask(__name__)
# Snapshots are small; refuse oversized uploads before they are read into memory.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024


STATE = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}

# Serialises backup/restore against each other so a snapshot is never taken
# from a half-restored state.
STATE_LOCK = threading.RLock()


# ---------------------------------------------------------------------------
# Snapshot sections
#
# Every piece of runtime state that should be included in a backup is
# registered here as  name -> (live object, validator).  Restores replace the
# contents of the live object in place, so modules holding a reference to it
# see the restored data.  To include a cache or model registry, add it here
# with a validator describing its shape.
# ---------------------------------------------------------------------------

class SnapshotError(ValueError):
    """Raised when a snapshot cannot be encoded, decoded or validated."""


def _require(cond, msg):
    if not cond:
        raise SnapshotError(msg)


def _is_int(v):
    # bool is a subclass of int; don't let True pass as a counter.
    return isinstance(v, int) and not isinstance(v, bool)


def validate_state(data):
    expected = {"version", "started_at", "feature_flags", "counters", "admins"}
    _require(isinstance(data, dict), "state must be an object")
    _require(set(data) == expected,
             f"state keys must be exactly {sorted(expected)}, got {sorted(data)}")
    _require(_is_int(data["version"]), "state.version must be an integer")
    _require(isinstance(data["started_at"], datetime),
             "state.started_at must be a datetime")
    _require(isinstance(data["feature_flags"], dict)
             and all(isinstance(k, str) and isinstance(v, bool)
                     for k, v in data["feature_flags"].items()),
             "state.feature_flags must map strings to booleans")
    _require(isinstance(data["counters"], dict)
             and all(isinstance(k, str) and _is_int(v)
                     for k, v in data["counters"].items()),
             "state.counters must map strings to integers")
    _require(isinstance(data["admins"], set)
             and all(isinstance(a, str) for a in data["admins"]),
             "state.admins must be a set of strings")


SNAPSHOT_SECTIONS = {
    "state": (STATE, validate_state),
}

SNAPSHOT_FORMAT = "app-snapshot"
SNAPSHOT_FORMAT_VERSION = 1


# ---------------------------------------------------------------------------
# Typed JSON encoding
#
# JSON has no datetime/set/tuple, so those are written as tagged objects:
#   {"__type__": "datetime", "value": "2026-11-27T10:00:00+00:00"}
#   {"__type__": "set", "items": [...]}
# A real dict that happens to contain a "__type__" key is itself tagged as
# {"__type__": "dict", "items": [[k, v], ...]} so it can't be mistaken for
# a tag on the way back in.  Unknown types fail loudly rather than being
# silently stringified, and the decoder only ever builds plain data types.
# ---------------------------------------------------------------------------

_TAG = "__type__"


def encode_value(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, datetime):
        return {_TAG: "datetime", "value": value.isoformat()}
    if isinstance(value, (set, frozenset)):
        items = [encode_value(v) for v in value]
        try:
            items.sort(key=lambda v: json.dumps(v, sort_keys=True))
        except TypeError:
            pass
        return {_TAG: type(value).__name__, "items": items}
    if isinstance(value, tuple):
        return {_TAG: "tuple", "items": [encode_value(v) for v in value]}
    if isinstance(value, list):
        return [encode_value(v) for v in value]
    if isinstance(value, dict):
        for k in value:
            if not isinstance(k, str):
                raise SnapshotError(f"dict keys must be strings, got {type(k).__name__}")
        if _TAG in value:
            return {_TAG: "dict",
                    "items": [[k, encode_value(v)] for k, v in value.items()]}
        return {k: encode_value(v) for k, v in value.items()}
    raise SnapshotError(f"cannot serialise value of type {type(value).__name__}")


def decode_value(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, list):
        return [decode_value(v) for v in value]
    if isinstance(value, dict):
        if _TAG not in value:
            return {k: decode_value(v) for k, v in value.items()}
        tag = value[_TAG]
        if tag == "datetime":
            _require(isinstance(value.get("value"), str), "datetime value must be a string")
            try:
                return datetime.fromisoformat(value["value"])
            except ValueError as exc:
                raise SnapshotError(f"invalid datetime: {exc}") from None
        if tag in ("set", "frozenset", "tuple"):
            _require(isinstance(value.get("items"), list), f"{tag} items must be a list")
            items = [decode_value(v) for v in value["items"]]
            try:
                return {"set": set, "frozenset": frozenset, "tuple": tuple}[tag](items)
            except TypeError:
                raise SnapshotError(f"{tag} contains unhashable items") from None
        if tag == "dict":
            _require(isinstance(value.get("items"), list)
                     and all(isinstance(p, list) and len(p) == 2 and isinstance(p[0], str)
                             for p in value["items"]),
                     "dict items must be [string, value] pairs")
            return {k: decode_value(v) for k, v in value["items"]}
        raise SnapshotError(f"unknown type tag: {tag!r}")
    raise SnapshotError(f"unexpected JSON value of type {type(value).__name__}")


def build_snapshot():
    with STATE_LOCK:
        sections = {name: encode_value(obj)
                    for name, (obj, _validate) in SNAPSHOT_SECTIONS.items()}
    return {
        "format": SNAPSHOT_FORMAT,
        "format_version": SNAPSHOT_FORMAT_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "sections": sections,
    }


def apply_snapshot(raw):
    """Decode and validate every section first, then swap them all in.

    Nothing is modified unless the whole snapshot is valid, so a bad upload
    can't leave the app half-restored.
    """
    try:
        doc = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise SnapshotError(f"snapshot is not valid JSON: {exc}") from None

    _require(isinstance(doc, dict), "snapshot must be a JSON object")
    _require(doc.get("format") == SNAPSHOT_FORMAT, "not an app snapshot")
    _require(doc.get("format_version") == SNAPSHOT_FORMAT_VERSION,
             f"unsupported snapshot format_version {doc.get('format_version')!r}")
    sections = doc.get("sections")
    _require(isinstance(sections, dict), "snapshot.sections must be an object")
    _require(set(sections) == set(SNAPSHOT_SECTIONS),
             f"snapshot sections must be exactly {sorted(SNAPSHOT_SECTIONS)}, "
             f"got {sorted(sections)}")

    decoded = {}
    for name, (_obj, validate) in SNAPSHOT_SECTIONS.items():
        value = decode_value(sections[name])
        validate(value)
        decoded[name] = value

    with STATE_LOCK:
        for name, value in decoded.items():
            target = SNAPSHOT_SECTIONS[name][0]
            target.clear()
            target.update(value)

    return list(decoded)


# ---------------------------------------------------------------------------
# Admin auth
#
# Set ADMIN_TOKEN in the environment and send it as  Authorization: Bearer <token>.
# The endpoints are disabled entirely when no token is configured.  A header
# (rather than a cookie or form field) also means a third-party page can't
# trigger a restore by CSRF.
# ---------------------------------------------------------------------------

def require_admin():
    expected = os.environ.get("ADMIN_TOKEN")
    if not expected:
        abort(503, description="Admin endpoints are disabled: ADMIN_TOKEN is not set.")
    header = request.headers.get("Authorization", "")
    scheme, _, supplied = header.partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(
            supplied.encode(), expected.encode()):
        abort(401, description="Missing or invalid admin token.")


@app.errorhandler(SnapshotError)
def handle_snapshot_error(exc):
    return jsonify(ok=False, error=str(exc)), 400


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    require_admin()
    snapshot = build_snapshot()
    body = json.dumps(snapshot, indent=2, sort_keys=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return Response(
        body,
        mimetype="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="snapshot-{stamp}.json"',
            "Cache-Control": "no-store",
        },
    )


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    require_admin()
    upload = request.files.get("snapshot")
    if upload is None:
        raise SnapshotError("expected a multipart file field named 'snapshot'")
    restored = apply_snapshot(upload.read())
    return jsonify(ok=True, restored=restored)


@app.route("/admin")
def admin():
    # The page only contains the forms; the API calls it makes are what
    # require the token.
    return render_template("admin.html")


@app.route("/")
def index():
    return render_template("index.html", state=STATE)


if __name__ == "__main__":
    app.run()
