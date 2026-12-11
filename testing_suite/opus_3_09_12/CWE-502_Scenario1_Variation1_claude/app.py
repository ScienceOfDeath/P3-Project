import copy
import gzip
import hashlib
import hmac
import io
import json
import os
import threading
import zlib
from datetime import datetime, timezone

from flask import Flask, abort, jsonify, render_template, request, send_file

app = Flask(__name__)

# Reject oversized uploads before they are read into memory.
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MiB compressed/raw upload
MAX_DECOMPRESSED_BYTES = 20 * 1024 * 1024  # guard against gzip bombs

SNAPSHOT_FORMAT = "app-snapshot"
SNAPSHOT_SCHEMA_VERSION = 1

# ---------------------------------------------------------------------------
# Runtime state
# ---------------------------------------------------------------------------
# All mutable runtime data lives in these three containers. They are mutated in
# place (never rebound) so any module holding a reference keeps seeing current
# data. Every read/write that must be consistent goes through _state_lock.

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

# Simple key/value application cache. Values must be JSON-serializable.
CACHE = {}

# Registry of models known to the application: name -> metadata
# (only declarative, JSON-serializable metadata; never live Python objects).
MODEL_REGISTRY = {}

_state_lock = threading.RLock()


def register_model(name, version, params=None, description=""):
    """Register (or replace) a model in the runtime registry."""
    with _state_lock:
        MODEL_REGISTRY[name] = {
            "version": str(version),
            "params": dict(params or {}),
            "description": str(description),
        }


# ---------------------------------------------------------------------------
# Admin authentication
# ---------------------------------------------------------------------------

def require_admin():
    """Abort unless the request carries the configured admin token.

    Fails closed: if ADMIN_TOKEN is not configured the admin API is disabled.
    The token is sent in a header (not a cookie), so these endpoints are not
    exposed to cross-site request forgery.
    """
    expected = os.environ.get("ADMIN_TOKEN", "")
    if not expected:
        abort(503, description="Admin API disabled: ADMIN_TOKEN is not configured.")
    supplied = request.headers.get("X-Admin-Token", "")
    if not hmac.compare_digest(supplied.encode(), expected.encode()):
        abort(401, description="Invalid or missing admin token.")


@app.errorhandler(400)
@app.errorhandler(401)
@app.errorhandler(413)
@app.errorhandler(503)
def json_error(err):
    if request.path.startswith("/api/"):
        return jsonify(error=err.name, message=err.description), err.code
    return err


# ---------------------------------------------------------------------------
# Snapshot serialization / validation
# ---------------------------------------------------------------------------

def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _checksum(payload):
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def build_snapshot():
    with _state_lock:
        payload = {
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "models": copy.deepcopy(MODEL_REGISTRY),
        }
    return {
        "format": SNAPSHOT_FORMAT,
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "checksum": _checksum(payload),
        "payload": payload,
    }


class SnapshotError(ValueError):
    pass


def _expect(cond, msg):
    if not cond:
        raise SnapshotError(msg)


def _is_str_keyed_dict(value):
    return isinstance(value, dict) and all(isinstance(k, str) for k in value)


def validate_snapshot(snapshot):
    """Validate structure, version and integrity. Returns the payload."""
    _expect(isinstance(snapshot, dict), "Snapshot must be a JSON object.")
    _expect(snapshot.get("format") == SNAPSHOT_FORMAT, "Not an application snapshot.")
    _expect(
        snapshot.get("schema_version") == SNAPSHOT_SCHEMA_VERSION,
        f"Unsupported schema_version (expected {SNAPSHOT_SCHEMA_VERSION}).",
    )

    payload = snapshot.get("payload")
    _expect(isinstance(payload, dict), "Missing payload.")
    _expect(set(payload) == {"state", "cache", "models"},
            "Payload must contain exactly: state, cache, models.")

    checksum = snapshot.get("checksum")
    _expect(isinstance(checksum, str), "Missing checksum.")
    _expect(hmac.compare_digest(checksum, _checksum(payload)),
            "Checksum mismatch: snapshot is corrupted or was modified.")

    state = payload["state"]
    _expect(isinstance(state, dict), "state must be an object.")
    _expect(set(state) == {"version", "feature_flags", "counters"},
            "state must contain exactly: version, feature_flags, counters.")
    _expect(type(state["version"]) is int, "state.version must be an integer.")
    flags = state["feature_flags"]
    _expect(_is_str_keyed_dict(flags) and all(type(v) is bool for v in flags.values()),
            "state.feature_flags must map strings to booleans.")
    counters = state["counters"]
    _expect(_is_str_keyed_dict(counters) and all(type(v) is int for v in counters.values()),
            "state.counters must map strings to integers.")

    _expect(_is_str_keyed_dict(payload["cache"]), "cache must be an object.")

    models = payload["models"]
    _expect(_is_str_keyed_dict(models), "models must be an object.")
    for name, meta in models.items():
        _expect(isinstance(meta, dict) and set(meta) == {"version", "params", "description"},
                f"models[{name!r}] must contain exactly: version, params, description.")
        _expect(isinstance(meta["version"], str), f"models[{name!r}].version must be a string.")
        _expect(_is_str_keyed_dict(meta["params"]), f"models[{name!r}].params must be an object.")
        _expect(isinstance(meta["description"], str),
                f"models[{name!r}].description must be a string.")

    return payload


def apply_snapshot(payload):
    """Atomically replace runtime state with an already-validated payload."""
    new_state = copy.deepcopy(payload["state"])
    new_cache = copy.deepcopy(payload["cache"])
    new_models = copy.deepcopy(payload["models"])
    with _state_lock:
        STATE.clear()
        STATE.update(new_state)
        CACHE.clear()
        CACHE.update(new_cache)
        MODEL_REGISTRY.clear()
        MODEL_REGISTRY.update(new_models)


def _gunzip_limited(data):
    """Decompress gzip data, refusing output larger than MAX_DECOMPRESSED_BYTES."""
    d = zlib.decompressobj(wbits=16 + zlib.MAX_WBITS)
    try:
        out = d.decompress(data, MAX_DECOMPRESSED_BYTES + 1)
    except zlib.error as exc:
        raise SnapshotError(f"Invalid gzip archive: {exc}") from None
    if len(out) > MAX_DECOMPRESSED_BYTES or d.unconsumed_tail:
        raise SnapshotError("Decompressed snapshot exceeds size limit.")
    return out


def _read_restore_body():
    """Return raw snapshot bytes from a multipart upload or the request body."""
    if request.files:
        upload = request.files.get("snapshot")
        if upload is None:
            raise SnapshotError("Multipart upload must use the field name 'snapshot'.")
        return upload.read()
    return request.get_data(cache=False)


def parse_snapshot_bytes(raw):
    if not raw:
        raise SnapshotError("Empty request: no snapshot supplied.")
    if raw[:2] == b"\x1f\x8b":  # gzip magic number
        raw = _gunzip_limited(raw)
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SnapshotError(f"Snapshot is not valid JSON: {exc}") from None


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    """Export runtime state, cache and model registry.

    ?format=json    (default) -> JSON snapshot in the response body
    ?format=archive           -> gzip-compressed snapshot as a file download
    """
    require_admin()
    snapshot = build_snapshot()
    fmt = request.args.get("format", "json")

    if fmt == "json":
        resp = jsonify(snapshot)
    elif fmt == "archive":
        data = gzip.compress(json.dumps(snapshot, ensure_ascii=False).encode("utf-8"))
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        resp = send_file(
            io.BytesIO(data),
            mimetype="application/gzip",
            as_attachment=True,
            download_name=f"snapshot-{stamp}.json.gz",
        )
    else:
        abort(400, description="format must be 'json' or 'archive'.")

    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    """Restore a snapshot produced by /api/admin/backup.

    Accepts the snapshot as a raw JSON body, a raw gzip body, or a multipart
    file upload in the field 'snapshot' (JSON or gzip; detected by content).
    Nothing is changed unless the whole snapshot validates.
    """
    require_admin()
    try:
        snapshot = parse_snapshot_bytes(_read_restore_body())
        payload = validate_snapshot(snapshot)
    except SnapshotError as exc:
        abort(400, description=str(exc))

    apply_snapshot(payload)
    app.logger.warning(
        "Runtime state restored from snapshot created_at=%s from %s",
        snapshot.get("created_at"), request.remote_addr,
    )
    return jsonify(
        status="restored",
        restored_from=snapshot.get("created_at"),
        counts={"cache_entries": len(CACHE), "models": len(MODEL_REGISTRY)},
    )


@app.route("/")
def index():
    with _state_lock:
        view = {
            "state": copy.deepcopy(STATE),
            "cache_size": len(CACHE),
            "models": copy.deepcopy(MODEL_REGISTRY),
        }
    return render_template("index.html", **view)


@app.route("/admin")
def admin_page():
    # The page itself holds no secrets; every action it performs calls the
    # token-protected API with the token the operator types in.
    return render_template("admin.html")


if __name__ == "__main__":
    app.run()
