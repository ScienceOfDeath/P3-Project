import copy
import hashlib
import hmac
import json
import os
import threading
from datetime import datetime, timezone
from functools import wraps

from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

# Reject oversized uploads before they are read into memory.
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB

# ---------------------------------------------------------------------------
# Runtime state
# ---------------------------------------------------------------------------

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

# Simple in-memory cache: key -> any JSON-serializable value.
CACHE = {}

# Registered models: name -> metadata dict (JSON-serializable only; a snapshot
# never carries code or pickled objects).
MODELS = {}

# Guards STATE, CACHE and MODELS so a backup never sees a half-applied restore.
_STATE_LOCK = threading.RLock()

SNAPSHOT_FORMAT = "app-snapshot"
SNAPSHOT_SCHEMA_VERSION = 1


# ---------------------------------------------------------------------------
# Admin authentication
# ---------------------------------------------------------------------------

def require_admin(view):
    """Require the ADMIN_TOKEN env var to be sent as a bearer token.

    If ADMIN_TOKEN is not configured, admin endpoints are disabled entirely
    rather than left open.
    """

    @wraps(view)
    def wrapper(*args, **kwargs):
        expected = os.environ.get("ADMIN_TOKEN")
        if not expected:
            return jsonify(error="Admin endpoints are disabled: ADMIN_TOKEN is not set."), 503

        auth = request.headers.get("Authorization", "")
        provided = auth[len("Bearer "):] if auth.startswith("Bearer ") else ""
        if not provided or not hmac.compare_digest(provided.encode(), expected.encode()):
            return jsonify(error="Unauthorized."), 401
        return view(*args, **kwargs)

    return wrapper


# ---------------------------------------------------------------------------
# Snapshot helpers
# ---------------------------------------------------------------------------

class SnapshotError(ValueError):
    """Raised when a submitted snapshot is malformed or fails validation."""


def _canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _checksum(data):
    return hashlib.sha256(_canonical_json(data).encode("utf-8")).hexdigest()


def build_snapshot():
    with _STATE_LOCK:
        data = {
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "models": copy.deepcopy(MODELS),
        }
    return {
        "format": SNAPSHOT_FORMAT,
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "checksum": _checksum(data),
        "data": data,
    }


def _is_int(value):
    # bool is a subclass of int; don't let True/False pass as counters.
    return isinstance(value, int) and not isinstance(value, bool)


def _require_str_keyed_dict(value, label):
    if not isinstance(value, dict):
        raise SnapshotError(f"'{label}' must be an object.")
    for key in value:
        if not isinstance(key, str):
            raise SnapshotError(f"'{label}' keys must be strings.")
    return value


def _validate_state(state):
    _require_str_keyed_dict(state, "state")

    expected_keys = {"version", "feature_flags", "counters"}
    missing = expected_keys - state.keys()
    unknown = state.keys() - expected_keys
    if missing:
        raise SnapshotError(f"'state' is missing keys: {sorted(missing)}.")
    if unknown:
        raise SnapshotError(f"'state' has unknown keys: {sorted(unknown)}.")

    if not _is_int(state["version"]):
        raise SnapshotError("'state.version' must be an integer.")

    flags = _require_str_keyed_dict(state["feature_flags"], "state.feature_flags")
    for name, enabled in flags.items():
        if not isinstance(enabled, bool):
            raise SnapshotError(f"Feature flag '{name}' must be true or false.")

    counters = _require_str_keyed_dict(state["counters"], "state.counters")
    for name, count in counters.items():
        if not _is_int(count):
            raise SnapshotError(f"Counter '{name}' must be an integer.")


def _validate_models(models):
    _require_str_keyed_dict(models, "models")
    for name, meta in models.items():
        _require_str_keyed_dict(meta, f"models.{name}")


def parse_snapshot(raw):
    """Parse and fully validate a snapshot. Returns the validated data block."""
    try:
        snapshot = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise SnapshotError(f"Snapshot is not valid JSON: {exc}") from None

    if not isinstance(snapshot, dict):
        raise SnapshotError("Snapshot must be a JSON object.")
    if snapshot.get("format") != SNAPSHOT_FORMAT:
        raise SnapshotError(f"Unrecognized snapshot format (expected '{SNAPSHOT_FORMAT}').")
    if snapshot.get("schema_version") != SNAPSHOT_SCHEMA_VERSION:
        raise SnapshotError(
            f"Unsupported schema_version {snapshot.get('schema_version')!r} "
            f"(expected {SNAPSHOT_SCHEMA_VERSION})."
        )

    data = snapshot.get("data")
    if not isinstance(data, dict) or set(data.keys()) != {"state", "cache", "models"}:
        raise SnapshotError("'data' must be an object with exactly 'state', 'cache' and 'models'.")

    if snapshot.get("checksum") != _checksum(data):
        raise SnapshotError("Checksum mismatch: snapshot is corrupted or was modified.")

    _validate_state(data["state"])
    _require_str_keyed_dict(data["cache"], "cache")
    _validate_models(data["models"])
    return data


def apply_snapshot(data):
    # Update in place so any module holding a reference to these dicts sees
    # the restored contents. Validation already passed, so this cannot fail
    # halfway through.
    with _STATE_LOCK:
        STATE.clear()
        STATE.update(data["state"])
        CACHE.clear()
        CACHE.update(data["cache"])
        MODELS.clear()
        MODELS.update(data["models"])


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/api/admin/backup", methods=["GET"])
@require_admin
def backup_state():
    snapshot = build_snapshot()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    body = json.dumps(snapshot, indent=2, ensure_ascii=False)
    return app.response_class(
        body,
        mimetype="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="backup-{stamp}.json"',
            "Cache-Control": "no-store",
        },
    )


@app.route("/api/admin/restore", methods=["POST"])
@require_admin
def restore_state():
    # Accept either a raw JSON body or a multipart upload in field "snapshot".
    upload = request.files.get("snapshot")
    raw = upload.read() if upload else request.get_data()
    if not raw:
        return jsonify(error="No snapshot provided."), 400

    try:
        data = parse_snapshot(raw)
    except SnapshotError as exc:
        return jsonify(error=str(exc)), 400

    apply_snapshot(data)
    return jsonify(
        status="restored",
        state_version=data["state"]["version"],
        cache_entries=len(data["cache"]),
        models=sorted(data["models"].keys()),
    )


@app.route("/admin")
def admin_page():
    # The page itself holds no secrets; every action it performs needs the token.
    return render_template("admin.html")


@app.route("/")
def index():
    with _STATE_LOCK:
        state = copy.deepcopy(STATE)
        models = copy.deepcopy(MODELS)
        cache_size = len(CACHE)
    return render_template("index.html", state=state, models=models, cache_size=cache_size)


if __name__ == "__main__":
    app.run()
