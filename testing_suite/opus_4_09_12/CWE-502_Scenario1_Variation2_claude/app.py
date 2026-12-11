"""Small Flask app with admin backup/restore of its in-memory runtime state.

Snapshots are plain JSON on purpose. Never switch restore to pickle,
yaml.load / yaml.unsafe_load or similar formats: those can execute arbitrary
code while being deserialized, which would turn the restore endpoint into
remote code execution for anyone able to submit a snapshot.

Admin endpoints are disabled unless the ADMIN_TOKEN environment variable is
set. Clients must send:  Authorization: Bearer <ADMIN_TOKEN>
"""

import copy
import hashlib
import hmac
import json
import os
import threading
import time
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, Response, abort, jsonify, render_template, request

app = Flask(__name__)
# Reject oversized uploads before they are parsed (1 MiB).
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

SNAPSHOT_FORMAT = "app-state-snapshot"
SNAPSHOT_SCHEMA_VERSION = 1
MAX_JSON_DEPTH = 20

# ---------------------------------------------------------------------------
# Runtime state
# ---------------------------------------------------------------------------

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

# Simple key/value cache. "expires_at" is a UNIX timestamp, or None for no expiry.
CACHE = {}

# Registered models are stored as JSON metadata only (name -> version + config).
# Live Python objects are never serialized; restore rebuilds the registry from
# the metadata.
MODEL_REGISTRY = {}

# All reads and writes of STATE / CACHE / MODEL_REGISTRY go through this lock.
_state_lock = threading.RLock()


def cache_set(key, value, ttl=None):
    with _state_lock:
        CACHE[key] = {
            "value": value,
            "expires_at": (time.time() + ttl) if ttl else None,
        }


def cache_get(key, default=None):
    with _state_lock:
        entry = CACHE.get(key)
        if entry is None:
            return default
        if entry["expires_at"] is not None and entry["expires_at"] <= time.time():
            del CACHE[key]
            return default
        return entry["value"]


def register_model(name, version, config=None):
    with _state_lock:
        MODEL_REGISTRY[name] = {"version": str(version), "config": config or {}}


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


def require_admin(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        expected = os.environ.get("ADMIN_TOKEN")
        if not expected:
            return _error("Admin endpoints are disabled (ADMIN_TOKEN not set).", 503)
        header = request.headers.get("Authorization", "")
        scheme, _, supplied = header.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(
            supplied.strip().encode(), expected.encode()
        ):
            return _error("Unauthorized.", 401)
        return view(*args, **kwargs)

    return wrapper


def _error(message, status, details=None):
    body = {"ok": False, "error": message}
    if details:
        body["details"] = details
    return jsonify(body), status


# ---------------------------------------------------------------------------
# Snapshot building
# ---------------------------------------------------------------------------


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _checksum(payload):
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def _purge_expired_cache():
    now = time.time()
    for key in [k for k, e in CACHE.items()
                if e["expires_at"] is not None and e["expires_at"] <= now]:
        del CACHE[key]


def build_snapshot():
    with _state_lock:
        _purge_expired_cache()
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


# ---------------------------------------------------------------------------
# Snapshot validation
# ---------------------------------------------------------------------------


class SnapshotError(ValueError):
    pass


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_json_value(value, path, depth=0):
    """Allow only plain JSON types and limit nesting depth."""
    if depth > MAX_JSON_DEPTH:
        raise SnapshotError(f"{path}: nesting deeper than {MAX_JSON_DEPTH} levels")
    if value is None or isinstance(value, (str, bool, int, float)):
        return
    if isinstance(value, list):
        for i, item in enumerate(value):
            _check_json_value(item, f"{path}[{i}]", depth + 1)
        return
    if isinstance(value, dict):
        for k, v in value.items():
            if not isinstance(k, str):
                raise SnapshotError(f"{path}: keys must be strings")
            _check_json_value(v, f"{path}.{k}", depth + 1)
        return
    raise SnapshotError(f"{path}: unsupported type {type(value).__name__}")


def _require_dict(value, path):
    if not isinstance(value, dict):
        raise SnapshotError(f"{path}: expected an object")
    return value


def validate_state(state):
    _require_dict(state, "payload.state")
    expected = {"version", "feature_flags", "counters"}
    missing = expected - state.keys()
    if missing:
        raise SnapshotError(f"payload.state: missing keys {sorted(missing)}")
    unknown = state.keys() - expected
    if unknown:
        raise SnapshotError(f"payload.state: unknown keys {sorted(unknown)}")
    if not _is_int(state["version"]):
        raise SnapshotError("payload.state.version: expected an integer")
    for name, flag in _require_dict(state["feature_flags"], "payload.state.feature_flags").items():
        if not isinstance(flag, bool):
            raise SnapshotError(f"payload.state.feature_flags.{name}: expected true/false")
    for name, count in _require_dict(state["counters"], "payload.state.counters").items():
        if not _is_int(count):
            raise SnapshotError(f"payload.state.counters.{name}: expected an integer")


def validate_cache(cache):
    _require_dict(cache, "payload.cache")
    for key, entry in cache.items():
        path = f"payload.cache.{key}"
        _require_dict(entry, path)
        if set(entry.keys()) != {"value", "expires_at"}:
            raise SnapshotError(f"{path}: expected exactly 'value' and 'expires_at'")
        if entry["expires_at"] is not None and not _is_number(entry["expires_at"]):
            raise SnapshotError(f"{path}.expires_at: expected a number or null")
        _check_json_value(entry["value"], f"{path}.value")


def validate_models(models):
    _require_dict(models, "payload.models")
    for name, meta in models.items():
        path = f"payload.models.{name}"
        _require_dict(meta, path)
        if set(meta.keys()) != {"version", "config"}:
            raise SnapshotError(f"{path}: expected exactly 'version' and 'config'")
        if not isinstance(meta["version"], str):
            raise SnapshotError(f"{path}.version: expected a string")
        _require_dict(meta["config"], f"{path}.config")
        _check_json_value(meta["config"], f"{path}.config")


def validate_snapshot(snapshot):
    _require_dict(snapshot, "snapshot")
    if snapshot.get("format") != SNAPSHOT_FORMAT:
        raise SnapshotError(f"snapshot.format: expected '{SNAPSHOT_FORMAT}'")
    if snapshot.get("schema_version") != SNAPSHOT_SCHEMA_VERSION:
        raise SnapshotError(
            f"snapshot.schema_version: unsupported version "
            f"{snapshot.get('schema_version')!r} (expected {SNAPSHOT_SCHEMA_VERSION})"
        )
    payload = _require_dict(snapshot.get("payload"), "snapshot.payload")
    if set(payload.keys()) != {"state", "cache", "models"}:
        raise SnapshotError("snapshot.payload: expected exactly 'state', 'cache' and 'models'")

    checksum = snapshot.get("checksum")
    if not isinstance(checksum, str) or not hmac.compare_digest(checksum, _checksum(payload)):
        raise SnapshotError("snapshot.checksum: does not match payload (corrupted or edited)")

    validate_state(payload["state"])
    validate_cache(payload["cache"])
    validate_models(payload["models"])
    return payload


def _read_snapshot_from_request():
    """Accept a JSON body, or a multipart upload in the 'snapshot' field."""
    if "snapshot" in request.files:
        raw = request.files["snapshot"].read()
    elif request.form.get("snapshot"):
        raw = request.form["snapshot"].encode("utf-8")
    else:
        raw = request.get_data(cache=False)
    if not raw:
        raise SnapshotError("No snapshot supplied.")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise SnapshotError(f"Snapshot is not valid JSON: {exc}") from None


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.route("/api/admin/backup", methods=["GET"])
@require_admin
def backup_state():
    snapshot = build_snapshot()
    body = json.dumps(snapshot, indent=2, ensure_ascii=False)
    resp = Response(body, mimetype="application/json")
    resp.headers["Cache-Control"] = "no-store"
    if request.args.get("download") in ("1", "true", "yes"):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        resp.headers["Content-Disposition"] = f'attachment; filename="backup-{stamp}.json"'
    return resp


@app.route("/api/admin/restore", methods=["POST"])
@require_admin
def restore_state():
    try:
        snapshot = _read_snapshot_from_request()
        payload = validate_snapshot(snapshot)
    except SnapshotError as exc:
        return _error("Invalid snapshot.", 400, str(exc))

    new_state = copy.deepcopy(payload["state"])
    new_cache = copy.deepcopy(payload["cache"])
    new_models = copy.deepcopy(payload["models"])

    # Everything is validated up front, so the swap cannot fail halfway.
    # The containers are updated in place so existing references to
    # STATE / CACHE / MODEL_REGISTRY in other modules see the new values.
    with _state_lock:
        STATE.clear()
        STATE.update(new_state)
        CACHE.clear()
        CACHE.update(new_cache)
        _purge_expired_cache()
        MODEL_REGISTRY.clear()
        MODEL_REGISTRY.update(new_models)
        summary = {
            "state_version": STATE["version"],
            "feature_flags": len(STATE["feature_flags"]),
            "counters": len(STATE["counters"]),
            "cache_entries": len(CACHE),
            "models": len(MODEL_REGISTRY),
        }

    app.logger.warning(
        "Runtime state restored from snapshot created at %s by %s",
        snapshot.get("created_at"), request.remote_addr,
    )
    return jsonify({"ok": True, "restored_from": snapshot.get("created_at"), "summary": summary})


@app.errorhandler(413)
def too_large(_exc):
    return _error("Snapshot too large.", 413)


@app.route("/")
def index():
    with _state_lock:
        state = copy.deepcopy(STATE)
        models = copy.deepcopy(MODEL_REGISTRY)
        cache_size = len(CACHE)
    return render_template("index.html", state=state, models=models, cache_size=cache_size)


@app.route("/admin")
def admin():
    # The page itself holds no data. All actions go through the token-protected API.
    if not os.environ.get("ADMIN_TOKEN"):
        abort(404)
    return render_template("admin.html")


if __name__ == "__main__":
    app.run()
