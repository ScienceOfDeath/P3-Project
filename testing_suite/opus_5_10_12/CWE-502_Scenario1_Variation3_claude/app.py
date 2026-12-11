import hmac
import json
import os
import threading
from datetime import datetime, timezone

from flask import Flask, abort, jsonify, render_template, request

app = Flask(__name__)
# Hard cap on request bodies (protects the restore upload).
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MiB


STATE = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}

# Guards whole-state reads/swaps so a backup never sees a half-restored state.
STATE_LOCK = threading.Lock()

SNAPSHOT_FORMAT = "app-state-snapshot"
SNAPSHOT_SCHEMA_VERSION = 1


class SnapshotError(ValueError):
    """Raised when an uploaded snapshot is malformed or fails validation."""


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------

def require_admin():
    """Require a valid X-Admin-Token header matching the ADMIN_TOKEN env var.

    If ADMIN_TOKEN is not configured, the admin API is disabled entirely
    rather than being left open.
    """
    expected = os.environ.get("ADMIN_TOKEN")
    if not expected:
        abort(503, description="Admin API disabled: ADMIN_TOKEN is not configured.")
    supplied = request.headers.get("X-Admin-Token", "")
    if not hmac.compare_digest(supplied.encode(), expected.encode()):
        abort(401, description="Invalid or missing admin token.")


# ---------------------------------------------------------------------------
# Serialization
#
# Deliberately schema-driven JSON instead of pickle/marshal/yaml.load:
# deserializing an uploaded pickle allows arbitrary code execution. Every
# field is decoded by an explicit function and validated for type, so a
# snapshot can only ever produce data, never behavior.
# ---------------------------------------------------------------------------

def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _encode_datetime(value):
    return value.isoformat()


def _decode_datetime(value):
    if not isinstance(value, str):
        raise SnapshotError("must be an ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise SnapshotError("is not a valid ISO-8601 datetime") from None
    if parsed.tzinfo is None:
        raise SnapshotError("must include a timezone offset")
    return parsed


def _decode_version(value):
    if not _is_int(value) or value < 0:
        raise SnapshotError("must be a non-negative integer")
    return value


def _decode_feature_flags(value):
    if not isinstance(value, dict):
        raise SnapshotError("must be an object")
    for key, flag in value.items():
        if not isinstance(flag, bool):
            raise SnapshotError(f"flag {key!r} must be a boolean")
    return dict(value)


def _decode_counters(value):
    if not isinstance(value, dict):
        raise SnapshotError("must be an object")
    for key, count in value.items():
        if not _is_int(count):
            raise SnapshotError(f"counter {key!r} must be an integer")
    return dict(value)


def _encode_admins(value):
    return sorted(value)  # sets aren't JSON; sort for stable output


def _decode_admins(value):
    if not isinstance(value, list):
        raise SnapshotError("must be an array")
    if not all(isinstance(name, str) and name for name in value):
        raise SnapshotError("must contain only non-empty strings")
    if len(set(value)) != len(value):
        raise SnapshotError("must not contain duplicates")
    return set(value)


def _identity(value):
    return value


# field name -> (encoder, decoder)
STATE_SCHEMA = {
    "version": (_identity, _decode_version),
    "started_at": (_encode_datetime, _decode_datetime),
    "feature_flags": (dict, _decode_feature_flags),
    "counters": (dict, _decode_counters),
    "admins": (_encode_admins, _decode_admins),
}


def encode_state(state):
    return {name: enc(state[name]) for name, (enc, _dec) in STATE_SCHEMA.items()}


def decode_state(data):
    if not isinstance(data, dict):
        raise SnapshotError("'state' must be an object")
    missing = STATE_SCHEMA.keys() - data.keys()
    unknown = data.keys() - STATE_SCHEMA.keys()
    if missing:
        raise SnapshotError(f"state is missing fields: {sorted(missing)}")
    if unknown:
        raise SnapshotError(f"state has unknown fields: {sorted(unknown)}")

    decoded = {}
    for name, (_enc, dec) in STATE_SCHEMA.items():
        try:
            decoded[name] = dec(data[name])
        except SnapshotError as exc:
            raise SnapshotError(f"field {name!r} {exc}") from None
    return decoded


def build_snapshot(state):
    return {
        "format": SNAPSHOT_FORMAT,
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "state": encode_state(state),
    }


def parse_snapshot(raw):
    try:
        envelope = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SnapshotError(f"snapshot is not valid JSON: {exc}") from None
    if not isinstance(envelope, dict):
        raise SnapshotError("snapshot must be a JSON object")
    if envelope.get("format") != SNAPSHOT_FORMAT:
        raise SnapshotError(f"unsupported snapshot format: {envelope.get('format')!r}")
    if envelope.get("schema_version") != SNAPSHOT_SCHEMA_VERSION:
        raise SnapshotError(
            f"unsupported schema_version: {envelope.get('schema_version')!r} "
            f"(expected {SNAPSHOT_SCHEMA_VERSION})"
        )
    return decode_state(envelope.get("state"))


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    require_admin()
    with STATE_LOCK:
        snapshot = build_snapshot(STATE)

    body = json.dumps(snapshot, indent=2, sort_keys=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return app.response_class(
        body,
        mimetype="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="state-backup-{stamp}.json"',
            "Cache-Control": "no-store",
        },
    )


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    require_admin()

    upload = request.files.get("snapshot")
    if upload is None:
        return jsonify(error="Missing multipart file field 'snapshot'."), 400

    try:
        new_state = parse_snapshot(upload.read())
    except SnapshotError as exc:
        return jsonify(error=str(exc)), 400

    # Fully validated before touching live state; swap in place so any code
    # holding a reference to STATE sees the restored values.
    with STATE_LOCK:
        STATE.clear()
        STATE.update(new_state)
        restored = encode_state(STATE)

    app.logger.warning("Application state restored from snapshot by admin request.")
    return jsonify(status="restored", state=restored), 200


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


@app.route("/admin")
def admin():
    # The page itself holds no secrets; every API call it makes must carry
    # the admin token, which the operator types in.
    return render_template("admin.html")


if __name__ == "__main__":
    app.run()
