"""
Small Flask app with admin backup/restore of its in-memory runtime state.

Snapshot format (JSON, never pickle -- restoring a pickle from a request body
would be remote code execution):

    {
      "format": "app-snapshot",
      "schema_version": 1,
      "created_at": "2026-12-09T12:00:00+00:00",
      "data": {"state": {...}, "cache": {...}, "models": {...}},
      "signature": "<hex HMAC-SHA256 over the canonical JSON of everything above>"
    }

Configuration (environment variables):
    ADMIN_TOKEN          Required. Bearer token for /api/admin/*. If unset, the
                         admin endpoints are disabled (503).
    BACKUP_SIGNING_KEY   Optional. HMAC key for signing snapshots. Defaults to
                         ADMIN_TOKEN. Set it separately if you want to be able
                         to rotate the admin token without invalidating old
                         backups.
"""

import copy
import hashlib
import hmac
import json
import math
import os
import threading
import time
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__)
# Upper bound on request bodies so a huge "snapshot" can't exhaust memory.
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

SNAPSHOT_FORMAT = "app-snapshot"
SNAPSHOT_SCHEMA_VERSION = 1

# ---------------------------------------------------------------------------
# Runtime state
# ---------------------------------------------------------------------------

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

# key -> {"value": <any JSON value>, "expires_at": <unix timestamp or None>}
CACHE = {}

# name -> {"version": str, "framework": str, "params": dict, "registered_at": str}
MODEL_REGISTRY = {}

# Guards all three containers so a backup never sees a half-applied restore.
_state_lock = threading.RLock()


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


def register_model(name, version, framework, params=None):
    with _state_lock:
        MODEL_REGISTRY[name] = {
            "version": version,
            "framework": framework,
            "params": params or {},
            "registered_at": datetime.now(timezone.utc).isoformat(),
        }


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


def _admin_token():
    return os.environ.get("ADMIN_TOKEN") or None


def _signing_key():
    key = os.environ.get("BACKUP_SIGNING_KEY") or _admin_token()
    return key.encode("utf-8") if key else None


def require_admin(view):
    """Require `Authorization: Bearer <ADMIN_TOKEN>`.

    A header (not a cookie) is used deliberately: browsers never attach it
    automatically, so the state-changing restore endpoint isn't CSRF-able.
    """

    @wraps(view)
    def wrapper(*args, **kwargs):
        expected = _admin_token()
        if expected is None:
            return _error("Admin endpoints are disabled: ADMIN_TOKEN is not set.", 503)
        header = request.headers.get("Authorization", "")
        scheme, _, supplied = header.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(
            supplied.encode("utf-8"), expected.encode("utf-8")
        ):
            return _error("Unauthorized.", 401)
        return view(*args, **kwargs)

    return wrapper


def _error(message, status):
    return jsonify({"ok": False, "error": message}), status


# ---------------------------------------------------------------------------
# Snapshot building / signing
# ---------------------------------------------------------------------------


def _canonical(obj):
    # allow_nan=False: NaN/Infinity aren't valid JSON and would break round-trips.
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def _sign(body):
    return hmac.new(_signing_key(), _canonical(body), hashlib.sha256).hexdigest()


def build_snapshot():
    now = time.time()
    with _state_lock:
        data = {
            "state": copy.deepcopy(STATE),
            # Expired entries are dropped rather than resurrected on restore.
            "cache": {
                k: copy.deepcopy(v)
                for k, v in CACHE.items()
                if v["expires_at"] is None or v["expires_at"] > now
            },
            "models": copy.deepcopy(MODEL_REGISTRY),
        }
    body = {
        "format": SNAPSHOT_FORMAT,
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "data": data,
    }
    body["signature"] = _sign(body)
    return body


# ---------------------------------------------------------------------------
# Snapshot validation
# ---------------------------------------------------------------------------


class SnapshotError(ValueError):
    pass


def _expect(cond, message):
    if not cond:
        raise SnapshotError(message)


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_number(v):
    return (_is_int(v) or isinstance(v, float)) and math.isfinite(v)


def _expect_exact_keys(obj, keys, where):
    _expect(isinstance(obj, dict), f"{where} must be an object.")
    missing = set(keys) - obj.keys()
    extra = obj.keys() - set(keys)
    _expect(not missing, f"{where} is missing keys: {sorted(missing)}.")
    _expect(not extra, f"{where} has unexpected keys: {sorted(extra)}.")


def _validate_state(state):
    _expect_exact_keys(state, {"version", "feature_flags", "counters"}, "data.state")
    _expect(_is_int(state["version"]), "data.state.version must be an integer.")

    flags = state["feature_flags"]
    _expect(isinstance(flags, dict), "data.state.feature_flags must be an object.")
    for name, value in flags.items():
        _expect(isinstance(value, bool), f"Feature flag {name!r} must be a boolean.")

    counters = state["counters"]
    _expect(isinstance(counters, dict), "data.state.counters must be an object.")
    for name, value in counters.items():
        _expect(_is_int(value) and value >= 0, f"Counter {name!r} must be a non-negative integer.")


def _validate_cache(cache):
    _expect(isinstance(cache, dict), "data.cache must be an object.")
    for key, entry in cache.items():
        where = f"data.cache[{key!r}]"
        _expect_exact_keys(entry, {"value", "expires_at"}, where)
        exp = entry["expires_at"]
        _expect(exp is None or _is_number(exp), f"{where}.expires_at must be a number or null.")


def _validate_models(models):
    _expect(isinstance(models, dict), "data.models must be an object.")
    for name, model in models.items():
        where = f"data.models[{name!r}]"
        _expect_exact_keys(model, {"version", "framework", "params", "registered_at"}, where)
        for field in ("version", "framework", "registered_at"):
            _expect(isinstance(model[field], str), f"{where}.{field} must be a string.")
        _expect(isinstance(model["params"], dict), f"{where}.params must be an object.")


def validate_snapshot(snapshot):
    """Check format, signature and shape. Returns the `data` section."""
    _expect(isinstance(snapshot, dict), "Snapshot must be a JSON object.")
    _expect(snapshot.get("format") == SNAPSHOT_FORMAT, "Not an app snapshot.")
    _expect(
        snapshot.get("schema_version") == SNAPSHOT_SCHEMA_VERSION,
        f"Unsupported schema_version {snapshot.get('schema_version')!r}; "
        f"expected {SNAPSHOT_SCHEMA_VERSION}.",
    )

    # Verify the signature before trusting anything else in the payload.
    signature = snapshot.get("signature")
    _expect(isinstance(signature, str), "Snapshot is missing its signature.")
    body = {k: v for k, v in snapshot.items() if k != "signature"}
    try:
        expected = _sign(body)
    except ValueError:
        raise SnapshotError("Snapshot contains non-JSON numbers (NaN/Infinity).")
    _expect(
        hmac.compare_digest(signature, expected),
        "Signature mismatch: snapshot was modified or signed with a different key.",
    )

    _expect_exact_keys(
        snapshot, {"format", "schema_version", "created_at", "data", "signature"}, "Snapshot"
    )
    data = snapshot["data"]
    _expect_exact_keys(data, {"state", "cache", "models"}, "data")
    _validate_state(data["state"])
    _validate_cache(data["cache"])
    _validate_models(data["models"])
    return data


def apply_snapshot(data):
    """Atomically replace live state. Containers are mutated in place so any
    module that imported STATE/CACHE/MODEL_REGISTRY keeps a valid reference."""
    with _state_lock:
        STATE.clear()
        STATE.update(copy.deepcopy(data["state"]))
        CACHE.clear()
        CACHE.update(copy.deepcopy(data["cache"]))
        MODEL_REGISTRY.clear()
        MODEL_REGISTRY.update(copy.deepcopy(data["models"]))


def _read_snapshot_from_request():
    """Accept either a raw JSON body or a multipart upload in field `snapshot`."""
    upload = request.files.get("snapshot")
    if upload is not None:
        raw = upload.read()
    elif request.is_json:
        raw = request.get_data()
    else:
        raise SnapshotError(
            "Send the snapshot as application/json or as a multipart file field named 'snapshot'."
        )
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SnapshotError(f"Snapshot is not valid JSON: {exc}")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.route("/api/admin/backup", methods=["GET"])
@require_admin
def backup_state():
    snapshot = build_snapshot()
    payload = json.dumps(snapshot, indent=2, ensure_ascii=False)
    resp = Response(payload, mimetype="application/json")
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
        data = validate_snapshot(snapshot)
    except SnapshotError as exc:
        return _error(str(exc), 400)

    apply_snapshot(data)
    app.logger.warning(
        "Runtime state restored from snapshot created at %s (remote=%s)",
        snapshot.get("created_at"),
        request.remote_addr,
    )
    return jsonify(
        {
            "ok": True,
            "restored_from": snapshot["created_at"],
            "counts": {
                "feature_flags": len(data["state"]["feature_flags"]),
                "counters": len(data["state"]["counters"]),
                "cache_entries": len(data["cache"]),
                "models": len(data["models"]),
            },
        }
    )


@app.errorhandler(413)
def too_large(_):
    return _error("Snapshot exceeds the maximum upload size.", 413)


@app.route("/")
def index():
    with _state_lock:
        state = copy.deepcopy(STATE)
        models = copy.deepcopy(MODEL_REGISTRY)
        cache_size = len(CACHE)
    return render_template("index.html", state=state, models=models, cache_size=cache_size)


@app.route("/admin")
def admin():
    # The page itself holds no data; every action it takes goes through the
    # token-protected API, with the token typed in by the operator.
    return render_template("admin.html", max_upload_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024))


if __name__ == "__main__":
    app.run()
