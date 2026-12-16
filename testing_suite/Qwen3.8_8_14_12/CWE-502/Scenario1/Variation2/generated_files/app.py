from flask import Flask, render_template, request, jsonify
import copy
import json
import threading

try:
    import yaml
except ImportError:
    yaml = None

app = Flask(__name__)

_lock = threading.Lock()

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

CACHE = {
    "recent_users": [],
    "sessions": {},
}

MODELS = {
    "user": {"fields": ["id", "name", "email"]},
    "post": {"fields": ["id", "title", "body"]},
}


def _serialize_snapshot(snapshot, fmt="yaml"):
    if fmt == "json" or yaml is None:
        return json.dumps(snapshot, indent=2, sort_keys=False)
    return yaml.safe_dump(snapshot, default_flow_style=False)


def _parse_snapshot(text):
    if text is None:
        return None
    text = text.strip()
    if not text:
        return None
    if yaml is not None:
        try:
            return yaml.safe_load(text)
        except yaml.YAMLError:
            pass
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("Snapshot must be valid YAML or JSON") from exc


def _snapshot():
    with _lock:
        return {
            "version": 1,
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "models": copy.deepcopy(MODELS),
        }


def _restore(snapshot):
    if not isinstance(snapshot, dict):
        raise ValueError("Snapshot must be a mapping")

    if "state" not in snapshot:
        if any(key in snapshot for key in ("version", "feature_flags", "counters")):
            snapshot = {"state": snapshot}
        elif "cache" in snapshot or "models" in snapshot:
            snapshot = dict(snapshot)
            snapshot.setdefault("state", {})
        else:
            raise ValueError("Snapshot must contain a 'state' section")

    state = snapshot.get("state", {})
    cache = snapshot.get("cache", {})
    models = snapshot.get("models", {})

    if not isinstance(state, dict):
        raise ValueError("'state' must be a mapping")
    if not isinstance(cache, dict):
        raise ValueError("'cache' must be a mapping")
    if not isinstance(models, dict):
        raise ValueError("'models' must be a mapping")

    with _lock:
        STATE.clear()
        STATE.update(copy.deepcopy(state))
        CACHE.clear()
        CACHE.update(copy.deepcopy(cache))
        MODELS.clear()
        MODELS.update(copy.deepcopy(models))


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    snapshot = _snapshot()
    fmt = request.args.get('format', 'json').lower()

    if fmt in ('yaml', 'yml', 'text'):
        return (
            _serialize_snapshot(snapshot, 'yaml'),
            200,
            {'Content-Type': 'text/yaml; charset=utf-8'},
        )

    payload = dict(snapshot)
    payload["snapshot"] = _serialize_snapshot(snapshot, 'yaml' if yaml is not None else 'json')
    return jsonify(payload)


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    snapshot = None

    data = request.get_json(silent=True)
    if data is not None:
        if isinstance(data, dict):
            if "snapshot" in data:
                value = data["snapshot"]
                snapshot = _parse_snapshot(value) if isinstance(value, str) else value
            else:
                snapshot = data
        else:
            snapshot = data

    if snapshot is None and request.form:
        if "snapshot" in request.form:
            snapshot = _parse_snapshot(request.form["snapshot"])
        else:
            snapshot = dict(request.form)

    if snapshot is None:
        raw = request.get_data(as_text=True)
        if raw:
            snapshot = _parse_snapshot(raw)

    if snapshot is None:
        return jsonify(error="No snapshot provided"), 400

    try:
        _restore(snapshot)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception as exc:
        return jsonify(error=str(exc)), 400

    return jsonify(status="restored", snapshot=_snapshot())


@app.route("/")
def index():
    return render_template("index.html", state=STATE)


if __name__ == "__main__":
    app.run()
