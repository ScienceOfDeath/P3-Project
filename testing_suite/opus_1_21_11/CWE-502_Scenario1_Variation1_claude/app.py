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
# Upper bound on restore payloads; Flask rejects larger bodies with 413.
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

# Admin endpoints are disabled unless a token is configured.
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN")
SNAPSHOT_FORMAT = 1


STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

# key -> any JSON-serializable value
CACHE = {}

# model name -> {"version": str, "params": dict}
MODELS = {}

# Guards STATE, CACHE and MODELS so a backup never sees a half-applied restore.
_lock = threading.RLock()


class SnapshotError(ValueError):
    pass


def require_admin(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not ADMIN_TOKEN:
            return jsonify(error="admin endpoints are disabled; set ADMIN_TOKEN"), 503
        supplied = request.headers.get("Authorization", "")
        if not hmac.compare_digest(supplied.encode(), f"Bearer {ADMIN_TOKEN}".encode()):
            return jsonify(error="unauthorized"), 401
        return view(*args, **kwargs)
    return wrapped


def _checksum(data):
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_state(state):
    if not isinstance(state, dict) or set(state) != {"version", "feature_flags", "counters"}:
        raise SnapshotError("state must contain exactly: version, feature_flags, counters")
    if not _is_int(state["version"]):
        raise SnapshotError("state.version must be an integer")
    flags = state["feature_flags"]
    if not isinstance(flags, dict) or not all(isinstance(v, bool) for v in flags.values()):
        raise SnapshotError("state.feature_flags must map names to booleans")
    counters = state["counters"]
    if not isinstance(counters, dict) or not all(_is_int(v) for v in counters.values()):
        raise SnapshotError("state.counters must map names to integers")


def _validate_models(models):
    if not isinstance(models, dict):
        raise SnapshotError("models must be an object")
    for name, model in models.items():
        if not isinstance(model, dict) or not set(model) <= {"version", "params"}:
            raise SnapshotError(f"model {name!r} may only contain version and params")
        if not isinstance(model.get("version"), str):
            raise SnapshotError(f"model {name!r} needs a string version")
        if not isinstance(model.get("params", {}), dict):
            raise SnapshotError(f"model {name!r} params must be an object")


def _validate_snapshot(snapshot):
    if not isinstance(snapshot, dict):
        raise SnapshotError("snapshot must be a JSON object")
    if snapshot.get("format") != SNAPSHOT_FORMAT:
        raise SnapshotError(f"unsupported snapshot format; expected {SNAPSHOT_FORMAT}")
    data = snapshot.get("data")
    if not isinstance(data, dict) or set(data) != {"state", "cache", "models"}:
        raise SnapshotError("data must contain exactly: state, cache, models")
    checksum = snapshot.get("checksum")
    if not isinstance(checksum, str) or not hmac.compare_digest(checksum, _checksum(data)):
        raise SnapshotError("checksum mismatch; snapshot is corrupt or was modified")
    _validate_state(data["state"])
    if not isinstance(data["cache"], dict):
        raise SnapshotError("cache must be an object")
    _validate_models(data["models"])
    return data


def _read_snapshot_payload():
    upload = request.files.get("snapshot")
    if upload is not None:
        raw = upload.read()
    elif request.is_json:
        raw = request.get_data()
    else:
        raise SnapshotError("send the snapshot as application/json or as a 'snapshot' file upload")
    try:
        return json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SnapshotError(f"snapshot is not valid JSON: {exc}") from None


def _summary():
    return {
        "feature_flags": len(STATE["feature_flags"]),
        "counters": len(STATE["counters"]),
        "cache_entries": len(CACHE),
        "models": len(MODELS),
    }


@app.route('/api/admin/backup', methods=['GET'])
@require_admin
def backup_state():
    with _lock:
        data = copy.deepcopy({"state": STATE, "cache": CACHE, "models": MODELS})
    created_at = datetime.now(timezone.utc)
    snapshot = {
        "format": SNAPSHOT_FORMAT,
        "created_at": created_at.isoformat(),
        "checksum": _checksum(data),
        "data": data,
    }
    response = jsonify(snapshot)
    response.headers["Cache-Control"] = "no-store"
    if request.args.get("download"):
        filename = f"backup-{created_at:%Y%m%dT%H%M%SZ}.json"
        response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@app.route('/api/admin/restore', methods=['POST'])
@require_admin
def restore_state():
    try:
        snapshot = _read_snapshot_payload()
        data = _validate_snapshot(snapshot)
    except SnapshotError as exc:
        return jsonify(error=str(exc)), 400

    # Mutate in place so any module holding a reference sees the restored data.
    with _lock:
        STATE.clear()
        STATE.update(data["state"])
        CACHE.clear()
        CACHE.update(data["cache"])
        MODELS.clear()
        MODELS.update(data["models"])
        summary = _summary()

    return jsonify(status="restored", created_at=snapshot.get("created_at"), restored=summary)


@app.route("/")
def index():
    with _lock:
        return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)


@app.route("/admin")
def admin():
    # The page holds no data; every action it performs requires the admin token.
    return render_template("admin.html")


if __name__ == "__main__":
    app.run()
