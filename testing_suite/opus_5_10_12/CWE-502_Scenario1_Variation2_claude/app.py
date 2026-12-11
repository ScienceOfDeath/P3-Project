"""Flask app with admin backup/restore of runtime state, cache and model registry.

Snapshot format: a JSON document (never pickle / unsafe YAML, since restore
accepts external input and those formats can execute code on load).

    {
      "format": "app-snapshot",
      "schema_version": 1,
      "created_at": "2026-12-10T12:00:00+00:00",
      "data": {"state": {...}, "cache": {...}, "models": {...}},
      "signature": "<hex HMAC-SHA256 of the canonical JSON of the fields above>"
    }

Configuration (environment variables):
    ADMIN_TOKEN      Required. Bearer token for /api/admin/*. If unset, the
                     admin API is disabled (503).
    SNAPSHOT_SECRET  Optional. HMAC key used to sign/verify snapshots.
                     Defaults to ADMIN_TOKEN.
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

from flask import Flask, Response, jsonify, render_template, request
from werkzeug.exceptions import BadRequest

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # cap restore uploads at 5 MB

SNAPSHOT_FORMAT = "app-snapshot"
SNAPSHOT_SCHEMA_VERSION = 1

# --------------------------------------------------------------------------
# Runtime state
# --------------------------------------------------------------------------
# All three containers are mutated in place (never rebound) so any module that
# imported a reference to them keeps seeing the live data after a restore.
# Every read/write that must be consistent goes through _LOCK.

_LOCK = threading.RLock()

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

# key -> {"value": <JSON value>, "expires_at": <unix ts float> | None}
CACHE = {}

# name -> {"version": str, "framework": str, "params": dict, "registered_at": iso str}
# Only metadata is stored/restored. Model weights/objects are never deserialized
# from a snapshot; reload them from trusted storage based on this metadata.
MODEL_REGISTRY = {}


def cache_set(key, value, ttl=None):
    with _LOCK:
        CACHE[key] = {
            "value": value,
            "expires_at": (time.time() + ttl) if ttl else None,
        }


def cache_get(key, default=None):
    with _LOCK:
        entry = CACHE.get(key)
        if entry is None:
            return default
        if entry["expires_at"] is not None and entry["expires_at"] <= time.time():
            del CACHE[key]
            return default
        return entry["value"]


def register_model(name, version, framework="unknown", params=None):
    with _LOCK:
        MODEL_REGISTRY[name] = {
            "version": str(version),
            "framework": framework,
            "params": dict(params or {}),
            "registered_at": datetime.now(timezone.utc).isoformat(),
        }


# Seed some example data so the pages have something to show.
cache_set("homepage:greeting", "Welcome!")
register_model("sentiment", "1.0.0", framework="sklearn", params={"threshold": 0.5})


# --------------------------------------------------------------------------
# Auth
# --------------------------------------------------------------------------

def _admin_token():
    return os.environ.get("ADMIN_TOKEN") or None


def _snapshot_secret():
    secret = os.environ.get("SNAPSHOT_SECRET") or _admin_token()
    return secret.encode("utf-8") if secret else None


def require_admin(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        expected = _admin_token()
        if not expected:
            return jsonify(error="Admin API disabled: ADMIN_TOKEN is not configured"), 503

        supplied = request.headers.get("X-Admin-Token", "")
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            supplied = auth[len("Bearer "):]

        if not supplied or not hmac.compare_digest(supplied.encode(), expected.encode()):
            return jsonify(error="Unauthorized"), 401
        return view(*args, **kwargs)

    return wrapper


# --------------------------------------------------------------------------
# Snapshot helpers
# --------------------------------------------------------------------------

def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _sign(unsigned):
    return hmac.new(_snapshot_secret(), _canonical(unsigned), hashlib.sha256).hexdigest()


def build_snapshot():
    now = time.time()
    with _LOCK:
        data = {
            "state": copy.deepcopy(STATE),
            # Expired entries are not worth backing up.
            "cache": {
                k: copy.deepcopy(v)
                for k, v in CACHE.items()
                if v["expires_at"] is None or v["expires_at"] > now
            },
            "models": copy.deepcopy(MODEL_REGISTRY),
        }
    unsigned = {
        "format": SNAPSHOT_FORMAT,
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "data": data,
    }
    return {**unsigned, "signature": _sign(unsigned)}


class SnapshotError(ValueError):
    pass


def _require(cond, msg):
    if not cond:
        raise SnapshotError(msg)


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def validate_snapshot(snap):
    """Verify envelope + signature + schema. Returns the `data` dict or raises."""
    _require(isinstance(snap, dict), "Snapshot must be a JSON object")
    _require(snap.get("format") == SNAPSHOT_FORMAT, "Unknown snapshot format")
    _require(snap.get("schema_version") == SNAPSHOT_SCHEMA_VERSION,
             f"Unsupported schema_version (expected {SNAPSHOT_SCHEMA_VERSION})")

    signature = snap.get("signature")
    _require(isinstance(signature, str), "Missing signature")
    unsigned = {k: v for k, v in snap.items() if k != "signature"}
    _require(set(unsigned) == {"format", "schema_version", "created_at", "data"},
             "Unexpected top-level fields")
    _require(hmac.compare_digest(signature, _sign(unsigned)),
             "Invalid signature: snapshot was modified or produced by another server")

    data = snap["data"]
    _require(isinstance(data, dict) and set(data) == {"state", "cache", "models"},
             "data must contain exactly: state, cache, models")

    # state
    state = data["state"]
    _require(isinstance(state, dict), "state must be an object")
    _require(_is_int(state.get("version")), "state.version must be an integer")
    flags = state.get("feature_flags")
    _require(isinstance(flags, dict) and all(isinstance(v, bool) for v in flags.values()),
             "state.feature_flags must map names to booleans")
    counters = state.get("counters")
    _require(isinstance(counters, dict) and all(_is_int(v) for v in counters.values()),
             "state.counters must map names to integers")

    # cache
    cache = data["cache"]
    _require(isinstance(cache, dict), "cache must be an object")
    for key, entry in cache.items():
        _require(isinstance(entry, dict) and set(entry) == {"value", "expires_at"},
                 f"cache[{key!r}] must have exactly value and expires_at")
        _require(entry["expires_at"] is None or _is_number(entry["expires_at"]),
                 f"cache[{key!r}].expires_at must be a number or null")

    # models
    models = data["models"]
    _require(isinstance(models, dict), "models must be an object")
    for name, meta in models.items():
        _require(isinstance(meta, dict), f"models[{name!r}] must be an object")
        _require(isinstance(meta.get("version"), str), f"models[{name!r}].version must be a string")
        _require(isinstance(meta.get("framework"), str), f"models[{name!r}].framework must be a string")
        _require(isinstance(meta.get("params"), dict), f"models[{name!r}].params must be an object")
        _require(isinstance(meta.get("registered_at"), str),
                 f"models[{name!r}].registered_at must be a string")

    return data


def apply_snapshot(data):
    """Replace live state atomically (validation has already passed)."""
    now = time.time()
    fresh_cache = {
        k: v for k, v in data["cache"].items()
        if v["expires_at"] is None or v["expires_at"] > now
    }
    with _LOCK:
        STATE.clear()
        STATE.update(copy.deepcopy(data["state"]))
        CACHE.clear()
        CACHE.update(copy.deepcopy(fresh_cache))
        MODEL_REGISTRY.clear()
        MODEL_REGISTRY.update(copy.deepcopy(data["models"]))
    return {
        "state_keys": len(STATE),
        "cache_entries": len(fresh_cache),
        "cache_entries_expired": len(data["cache"]) - len(fresh_cache),
        "models": len(MODEL_REGISTRY),
    }


# --------------------------------------------------------------------------
# Admin API
# --------------------------------------------------------------------------

@app.route("/api/admin/backup", methods=["GET"])
@require_admin
def backup_state():
    """Return a signed JSON snapshot. Add ?download=1 to get it as a file."""
    body = json.dumps(build_snapshot(), indent=2, ensure_ascii=False)
    resp = Response(body, mimetype="application/json")
    if request.args.get("download") in ("1", "true", "yes"):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        resp.headers["Content-Disposition"] = f'attachment; filename="backup-{stamp}.json"'
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/api/admin/restore", methods=["POST"])
@require_admin
def restore_state():
    """Accept a snapshot as a JSON body or a multipart upload field named 'snapshot'."""
    try:
        if "snapshot" in request.files:
            snap = json.loads(request.files["snapshot"].read().decode("utf-8"))
        else:
            snap = request.get_json(force=True, silent=False)
    except (ValueError, UnicodeDecodeError, BadRequest):
        # (RequestEntityTooLarge is not a BadRequest, so oversized uploads still get 413.)
        return jsonify(error="Body is not valid JSON"), 400

    try:
        data = validate_snapshot(snap)
    except SnapshotError as exc:
        return jsonify(error=str(exc)), 400

    summary = apply_snapshot(data)
    app.logger.warning("Runtime state restored from snapshot created at %s", snap["created_at"])
    return jsonify(status="restored", created_at=snap["created_at"], **summary)


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------

@app.route("/")
def index():
    with _LOCK:
        state = copy.deepcopy(STATE)
        models = copy.deepcopy(MODEL_REGISTRY)
    return render_template("index.html", state=state, models=models,
                           greeting=cache_get("homepage:greeting", "Welcome!"))


@app.route("/admin")
def admin_page():
    # The page itself holds no data; every action it performs calls the
    # token-protected API above.
    return render_template("admin.html")


if __name__ == "__main__":
    app.run()
