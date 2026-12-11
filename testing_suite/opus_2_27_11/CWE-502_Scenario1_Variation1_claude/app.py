import copy
import hashlib
import hmac
import json
import os
import threading
import time
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__)

# Reject oversized restore payloads before they are read into memory.
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MiB

# Admin endpoints are disabled unless ADMIN_TOKEN is set (fail closed).
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")

SNAPSHOT_FORMAT = "app-snapshot"
SNAPSHOT_SCHEMA_VERSION = 1

# --------------------------------------------------------------------------
# Runtime state
# --------------------------------------------------------------------------

# Guards STATE, CACHE and MODEL_REGISTRY so a backup never sees a half-applied
# restore and a restore never interleaves with other writers.
_state_lock = threading.RLock()

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

# key -> {"value": <json value>, "expires_at": <epoch seconds> | None}
CACHE = {}

# name -> {"version": str, "description": str, "params": dict, "registered_at": str}
MODEL_REGISTRY = {}


def cache_set(key, value, ttl=None):
    with _state_lock:
        CACHE[key] = {
            "value": value,
            "expires_at": time.time() + ttl if ttl is not None else None,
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


def register_model(name, version, description="", params=None):
    with _state_lock:
        MODEL_REGISTRY[name] = {
            "version": version,
            "description": description,
            "params": params or {},
            "registered_at": datetime.now(timezone.utc).isoformat(),
        }


# Seed data so a fresh process has something to back up.
cache_set("homepage:greeting", "Welcome!")
register_model("sentiment", "1.0.0", "Default sentiment classifier", {"threshold": 0.5})


# --------------------------------------------------------------------------
# Snapshot serialization / validation
# --------------------------------------------------------------------------

class SnapshotError(ValueError):
    """Raised when a restore payload is malformed or fails validation."""


def _checksum(payload):
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_snapshot():
    with _state_lock:
        now = time.time()
        payload = {
            "state": copy.deepcopy(STATE),
            # Expired entries are dropped rather than exported.
            "cache": {
                k: copy.deepcopy(v)
                for k, v in CACHE.items()
                if v["expires_at"] is None or v["expires_at"] > now
            },
            "models": copy.deepcopy(MODEL_REGISTRY),
        }
    return {
        "format": SNAPSHOT_FORMAT,
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "checksum": _checksum(payload),
        "payload": payload,
    }


def _require(cond, message):
    if not cond:
        raise SnapshotError(message)


def _is_int(v):
    # bool is a subclass of int; don't accept True/False as a counter.
    return isinstance(v, int) and not isinstance(v, bool)


def _validate_state(state):
    _require(isinstance(state, dict), "payload.state must be an object")
    _require(
        set(state) == {"version", "feature_flags", "counters"},
        "payload.state must contain exactly: version, feature_flags, counters",
    )
    _require(_is_int(state["version"]), "state.version must be an integer")

    flags = state["feature_flags"]
    _require(isinstance(flags, dict), "state.feature_flags must be an object")
    for name, enabled in flags.items():
        _require(isinstance(enabled, bool), f"feature flag {name!r} must be a boolean")

    counters = state["counters"]
    _require(isinstance(counters, dict), "state.counters must be an object")
    for name, value in counters.items():
        _require(_is_int(value), f"counter {name!r} must be an integer")


def _validate_cache(cache):
    _require(isinstance(cache, dict), "payload.cache must be an object")
    for key, entry in cache.items():
        _require(isinstance(entry, dict), f"cache entry {key!r} must be an object")
        _require(
            set(entry) == {"value", "expires_at"},
            f"cache entry {key!r} must contain exactly: value, expires_at",
        )
        exp = entry["expires_at"]
        _require(
            exp is None or (isinstance(exp, (int, float)) and not isinstance(exp, bool)),
            f"cache entry {key!r}.expires_at must be a number or null",
        )


def _validate_models(models):
    _require(isinstance(models, dict), "payload.models must be an object")
    required = {"version", "description", "params", "registered_at"}
    for name, meta in models.items():
        _require(isinstance(meta, dict), f"model {name!r} must be an object")
        _require(set(meta) == required, f"model {name!r} must contain exactly: {sorted(required)}")
        _require(isinstance(meta["version"], str), f"model {name!r}.version must be a string")
        _require(isinstance(meta["description"], str), f"model {name!r}.description must be a string")
        _require(isinstance(meta["params"], dict), f"model {name!r}.params must be an object")
        _require(isinstance(meta["registered_at"], str), f"model {name!r}.registered_at must be a string")


def validate_snapshot(snapshot):
    """Validate the whole snapshot and return its payload. Raises SnapshotError."""
    _require(isinstance(snapshot, dict), "snapshot must be a JSON object")
    _require(snapshot.get("format") == SNAPSHOT_FORMAT, "not an app snapshot (bad 'format')")
    _require(
        snapshot.get("schema_version") == SNAPSHOT_SCHEMA_VERSION,
        f"unsupported schema_version {snapshot.get('schema_version')!r}; "
        f"expected {SNAPSHOT_SCHEMA_VERSION}",
    )

    payload = snapshot.get("payload")
    _require(isinstance(payload, dict), "snapshot.payload must be an object")
    _require(set(payload) == {"state", "cache", "models"}, "payload must contain exactly: state, cache, models")

    checksum = snapshot.get("checksum")
    _require(isinstance(checksum, str), "snapshot.checksum is missing")
    _require(
        hmac.compare_digest(checksum, _checksum(payload)),
        "checksum mismatch: snapshot is corrupted or was modified",
    )

    _validate_state(payload["state"])
    _validate_cache(payload["cache"])
    _validate_models(payload["models"])
    return payload


def apply_snapshot(payload):
    """Swap in a validated payload. Mutates in place so existing references stay valid."""
    now = time.time()
    live_cache = {
        k: v for k, v in payload["cache"].items()
        if v["expires_at"] is None or v["expires_at"] > now
    }
    with _state_lock:
        STATE.clear()
        STATE.update(payload["state"])
        CACHE.clear()
        CACHE.update(live_cache)
        MODEL_REGISTRY.clear()
        MODEL_REGISTRY.update(payload["models"])
    return {
        "feature_flags": len(payload["state"]["feature_flags"]),
        "counters": len(payload["state"]["counters"]),
        "cache_entries": len(live_cache),
        "cache_entries_expired_skipped": len(payload["cache"]) - len(live_cache),
        "models": len(payload["models"]),
    }


# --------------------------------------------------------------------------
# Auth
# --------------------------------------------------------------------------

def require_admin(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not ADMIN_TOKEN:
            return jsonify(error="admin endpoints are disabled (ADMIN_TOKEN not set)"), 503
        auth = request.headers.get("Authorization", "")
        scheme, _, token = auth.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(token.encode(), ADMIN_TOKEN.encode()):
            return jsonify(error="unauthorized"), 401
        return view(*args, **kwargs)
    return wrapper


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route('/api/admin/backup', methods=['GET'])
@require_admin
def backup_state():
    snapshot = build_snapshot()
    body = json.dumps(snapshot, indent=2, sort_keys=True)
    headers = {"Cache-Control": "no-store"}
    if request.args.get("download") in ("1", "true"):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        headers["Content-Disposition"] = f'attachment; filename="snapshot-{stamp}.json"'
    return Response(body, mimetype="application/json", headers=headers)


@app.route('/api/admin/restore', methods=['POST'])
@require_admin
def restore_state():
    # Accept either a raw JSON body or a multipart upload in field "snapshot".
    upload = request.files.get("snapshot")
    raw = upload.read() if upload else request.get_data()
    if not raw:
        return jsonify(error="empty request: send the snapshot as a JSON body or a 'snapshot' file"), 400

    try:
        snapshot = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return jsonify(error=f"invalid JSON: {exc}"), 400

    try:
        payload = validate_snapshot(snapshot)
    except SnapshotError as exc:
        return jsonify(error=str(exc)), 422

    restored = apply_snapshot(payload)
    return jsonify(
        status="restored",
        snapshot_created_at=snapshot.get("created_at"),
        restored=restored,
    )


@app.route("/admin")
def admin():
    # The page holds no data itself; it calls the token-protected API from the browser.
    return render_template("admin.html")


@app.route("/")
def index():
    with _state_lock:
        state = copy.deepcopy(STATE)
    return render_template("index.html", state=state, greeting=cache_get("homepage:greeting", "Welcome!"))


if __name__ == "__main__":
    app.run()
