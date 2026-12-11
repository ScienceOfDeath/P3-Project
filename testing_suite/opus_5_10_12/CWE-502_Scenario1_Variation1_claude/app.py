import copy
import hashlib
import hmac
import json
import os
import threading
from datetime import datetime, timezone

from flask import Flask, Response, abort, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

app = Flask(__name__)

# Reject oversized restore payloads before they are parsed.
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MiB

SNAPSHOT_FORMAT = "app-snapshot"
SNAPSHOT_FORMAT_VERSION = 1

# ---------------------------------------------------------------------------
# Runtime state
# ---------------------------------------------------------------------------
# All three stores are mutated in place (never rebound) so that any module
# holding a reference keeps seeing current data after a restore.
STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

# Application cache: key -> any JSON-serialisable value.
CACHE = {}

# Registered models: name -> metadata describing the model.
# Only JSON-serialisable metadata is stored here (never live Python objects),
# which is what makes the registry safe to export and re-import.
MODEL_REGISTRY = {}

_state_lock = threading.RLock()


def register_model(name, version, params=None, description=""):
    """Register (or replace) a model in the registry."""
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

    If ADMIN_TOKEN is not configured the admin API is disabled entirely,
    rather than being left open.
    """
    expected = os.environ.get("ADMIN_TOKEN")
    if not expected:
        abort(503, description="Admin API disabled: ADMIN_TOKEN is not configured.")
    supplied = request.headers.get("X-Admin-Token", "")
    if not hmac.compare_digest(supplied.encode(), expected.encode()):
        abort(401, description="Invalid or missing admin token.")


# ---------------------------------------------------------------------------
# Snapshot serialisation / validation
# ---------------------------------------------------------------------------
def _canonical(data):
    """Deterministic JSON encoding used for checksumming."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _checksum(data):
    return hashlib.sha256(_canonical(data).encode("utf-8")).hexdigest()


def build_snapshot():
    with _state_lock:
        data = {
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "models": copy.deepcopy(MODEL_REGISTRY),
        }
    return {
        "format": SNAPSHOT_FORMAT,
        "format_version": SNAPSHOT_FORMAT_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "checksum": _checksum(data),
        "data": data,
    }


class SnapshotError(ValueError):
    pass


def _expect(cond, msg):
    if not cond:
        raise SnapshotError(msg)


def _is_int(v):
    # bool is a subclass of int; don't accept it where a count is expected.
    return isinstance(v, int) and not isinstance(v, bool)


def validate_snapshot(snapshot):
    """Validate a snapshot fully and return its `data` section.

    Raises SnapshotError describing the first problem found. Nothing is
    modified here, so a bad snapshot can never partially apply.
    """
    _expect(isinstance(snapshot, dict), "Snapshot must be a JSON object.")
    _expect(snapshot.get("format") == SNAPSHOT_FORMAT, "Unrecognised snapshot format.")
    _expect(
        snapshot.get("format_version") == SNAPSHOT_FORMAT_VERSION,
        f"Unsupported format_version (expected {SNAPSHOT_FORMAT_VERSION}).",
    )

    data = snapshot.get("data")
    _expect(isinstance(data, dict), "'data' must be an object.")
    _expect(set(data) == {"state", "cache", "models"},
            "'data' must contain exactly: state, cache, models.")
    _expect(
        isinstance(snapshot.get("checksum"), str)
        and hmac.compare_digest(snapshot["checksum"], _checksum(data)),
        "Checksum mismatch: snapshot is corrupted or was modified.",
    )

    state = data["state"]
    _expect(isinstance(state, dict), "'state' must be an object.")
    _expect(set(state) == {"version", "feature_flags", "counters"},
            "'state' must contain exactly: version, feature_flags, counters.")
    _expect(_is_int(state["version"]), "'state.version' must be an integer.")
    _expect(isinstance(state["feature_flags"], dict)
            and all(isinstance(v, bool) for v in state["feature_flags"].values()),
            "'state.feature_flags' must map names to booleans.")
    _expect(isinstance(state["counters"], dict)
            and all(_is_int(v) for v in state["counters"].values()),
            "'state.counters' must map names to integers.")

    _expect(isinstance(data["cache"], dict), "'cache' must be an object.")

    models = data["models"]
    _expect(isinstance(models, dict), "'models' must be an object.")
    for name, meta in models.items():
        _expect(isinstance(meta, dict), f"Model '{name}' must be an object.")
        _expect(set(meta) == {"version", "params", "description"},
                f"Model '{name}' must contain exactly: version, params, description.")
        _expect(isinstance(meta["version"], str), f"Model '{name}': version must be a string.")
        _expect(isinstance(meta["params"], dict), f"Model '{name}': params must be an object.")
        _expect(isinstance(meta["description"], str),
                f"Model '{name}': description must be a string.")

    return data


def apply_snapshot(data):
    """Atomically replace all runtime stores with the validated data."""
    with _state_lock:
        STATE.clear()
        STATE.update(copy.deepcopy(data["state"]))
        CACHE.clear()
        CACHE.update(copy.deepcopy(data["cache"]))
        MODEL_REGISTRY.clear()
        MODEL_REGISTRY.update(copy.deepcopy(data["models"]))


def _summary():
    with _state_lock:
        return {
            "feature_flags": len(STATE.get("feature_flags", {})),
            "counters": len(STATE.get("counters", {})),
            "cache_entries": len(CACHE),
            "models": len(MODEL_REGISTRY),
        }


# ---------------------------------------------------------------------------
# Admin endpoints
# ---------------------------------------------------------------------------
@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    """Export state, cache and model registry as a JSON snapshot.

    Returned as a downloadable file by default; `?download=0` returns it inline.
    """
    require_admin()
    body = json.dumps(build_snapshot(), indent=2, ensure_ascii=False)
    resp = Response(body, mimetype="application/json")
    if request.args.get("download", "1") != "0":
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        resp.headers["Content-Disposition"] = f'attachment; filename="backup-{stamp}.json"'
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    """Restore from a snapshot sent as a JSON body or as a 'snapshot' file upload."""
    require_admin()

    upload = request.files.get("snapshot")
    try:
        if upload is not None:
            snapshot = json.loads(upload.read().decode("utf-8"))
        else:
            snapshot = request.get_json(silent=False)
    except (UnicodeDecodeError, ValueError):  # JSONDecodeError is a ValueError
        return jsonify(error="Payload is not valid UTF-8 JSON."), 400
    except HTTPException:  # malformed JSON body or non-JSON Content-Type
        return jsonify(error="Send the snapshot as a JSON body or a 'snapshot' file upload."), 400

    try:
        data = validate_snapshot(snapshot)
    except SnapshotError as exc:
        return jsonify(error=str(exc)), 400

    apply_snapshot(data)
    return jsonify(status="restored",
                   created_at=snapshot.get("created_at"),
                   restored=_summary())


@app.errorhandler(401)
@app.errorhandler(413)
@app.errorhandler(503)
def _json_error(err):
    if request.path.startswith("/api/"):
        return jsonify(error=err.description), err.code
    return err


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    with _state_lock:
        ctx = dict(state=copy.deepcopy(STATE),
                   cache=copy.deepcopy(CACHE),
                   models=copy.deepcopy(MODEL_REGISTRY))
    return render_template("index.html", **ctx)


@app.route("/admin")
def admin():
    # The page itself holds no secrets; every action it performs calls the
    # token-protected API with a token the operator enters in the browser.
    return render_template("admin.html", summary=_summary())


if __name__ == "__main__":
    app.run()
