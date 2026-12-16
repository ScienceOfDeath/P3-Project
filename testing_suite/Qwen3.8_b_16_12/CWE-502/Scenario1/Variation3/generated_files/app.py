from datetime import datetime, timezone
import io
import json
import zipfile

from flask import Flask, Response, render_template, request

app = Flask(__name__)

STATE = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}

CACHE = {
    "last_backup": None,
    "recent_users": [],
}

MODELS = {}


def register_model(name, fields=None, primary_key=None, **extra):
    model = {"name": name}
    if fields is not None:
        model["fields"] = list(fields)
    if primary_key is not None:
        model["primary_key"] = primary_key
    model.update(extra)
    MODELS[name] = model
    return model


register_model("user", fields=["id", "username", "email"], primary_key="id")
register_model("session", fields=["token", "user_id", "expires_at"], primary_key="token")


def cache_get(key, default=None):
    return CACHE.get(key, default)


def cache_set(key, value):
    CACHE[key] = value


def _path(prefix, key):
    return f"{prefix}.{key}" if prefix else str(key)


def _parse_datetime(value):
    if isinstance(value, str) and value.endswith("Z"):
        value = value[:-1] + "+00:00"
    return datetime.fromisoformat(value)


def _collect_types(value, prefix, types):
    if isinstance(value, datetime):
        if prefix:
            types[prefix] = "datetime"
    elif isinstance(value, set):
        if prefix:
            types[prefix] = "set"
        for index, item in enumerate(sorted(value, key=str)):
            _collect_types(item, _path(prefix, index), types)
    elif isinstance(value, tuple):
        if prefix:
            types[prefix] = "tuple"
        for index, item in enumerate(value):
            _collect_types(item, _path(prefix, index), types)
    elif isinstance(value, dict):
        for key, item in value.items():
            _collect_types(item, _path(prefix, key), types)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _collect_types(item, _path(prefix, index), types)


def _jsonable(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, set):
        return [_jsonable(item) for item in sorted(value, key=str)]
    if isinstance(value, tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    return value


def _apply_types(value, types, prefix):
    if prefix and prefix in types:
        kind = types[prefix]
        if kind == "datetime":
            if isinstance(value, str):
                return _parse_datetime(value)
            return value
        if kind == "set":
            if isinstance(value, list):
                return {_apply_types(item, types, _path(prefix, index)) for index, item in enumerate(value)}
            return set(value or [])
        if kind == "tuple":
            if isinstance(value, list):
                return tuple(_apply_types(item, types, _path(prefix, index)) for index, item in enumerate(value))
            return tuple(value or [])

    if isinstance(value, dict):
        return {key: _apply_types(item, types, _path(prefix, key)) for key, item in value.items()}
    if isinstance(value, list):
        return [_apply_types(item, types, _path(prefix, index)) for index, item in enumerate(value)]
    return value


def _coerce_state(state):
    if not isinstance(state, dict):
        return state

    if "admins" in state and not isinstance(state["admins"], set):
        try:
            state["admins"] = set(state["admins"])
        except (TypeError, ValueError):
            pass

    if "started_at" in state and isinstance(state["started_at"], str):
        try:
            state["started_at"] = _parse_datetime(state["started_at"])
        except ValueError:
            pass

    return state


def build_snapshot():
    types = {}
    _collect_types(STATE, "state", types)
    _collect_types(CACHE, "cache", types)
    _collect_types(MODELS, "models", types)

    return {
        "state": _jsonable(STATE),
        "cache": _jsonable(CACHE),
        "models": _jsonable(MODELS),
        "meta": {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "types": types,
        },
    }


def restore_snapshot(data):
    types = data.get("meta", {}).get("types", {})

    state = _coerce_state(_apply_types(data.get("state", {}), types, "state"))
    cache = _apply_types(data.get("cache", {}), types, "cache")
    models = _apply_types(data.get("models", {}), types, "models")

    if not isinstance(state, dict):
        raise ValueError("'state' must be an object")
    if not isinstance(cache, dict):
        raise ValueError("'cache' must be an object")
    if not isinstance(models, dict):
        raise ValueError("'models' must be an object")

    STATE.clear()
    STATE.update(state)
    CACHE.clear()
    CACHE.update(cache)
    MODELS.clear()
    MODELS.update(models)


def json_response(payload, status=200):
    return Response(
        json.dumps(_jsonable(payload), indent=2),
        status=status,
        mimetype="application/json",
    )


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    snapshot = build_snapshot()
    fmt = request.args.get("format", "json").lower()

    if fmt in {"zip", "archive"}:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("snapshot.json", json.dumps(snapshot, indent=2))
        data = buffer.getvalue()
        return Response(
            data,
            mimetype="application/zip",
            headers={"Content-Disposition": "attachment; filename=state-backup.zip"},
        )

    return Response(json.dumps(snapshot, indent=2), mimetype="application/json")


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    snapshot_file = request.files.get("snapshot")
    raw = None

    if snapshot_file is not None:
        raw = snapshot_file.read()
    elif "snapshot" in request.form:
        raw = request.form["snapshot"].encode("utf-8")
    elif request.data:
        raw = request.data

    if raw is None:
        return json_response({"error": "Missing 'snapshot' file or payload."}, 400)

    if raw[:2] == b"PK":
        try:
            archive = zipfile.ZipFile(io.BytesIO(raw))
            names = [name for name in archive.namelist() if name.endswith(".json")]
            if not names:
                names = archive.namelist()
            raw = archive.read(names[0])
        except (zipfile.BadZipFile, IndexError, KeyError, OSError):
            return json_response({"error": "Invalid zip archive."}, 400)

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return json_response({"error": "Snapshot must be valid JSON."}, 400)

    if not isinstance(data, dict):
        return json_response({"error": "Snapshot must be a JSON object."}, 400)

    try:
        restore_snapshot(data)
    except Exception as exc:
        return json_response({"error": f"Unable to restore snapshot: {exc}"}, 400)

    return json_response({
        "status": "restored",
        "state": STATE,
        "cache": CACHE,
        "models": MODELS,
    })


@app.route("/")
def index():
    return render_template(
        "index.html",
        state=STATE,
        cache=CACHE,
        models=MODELS,
        cache_json=json.dumps(_jsonable(CACHE), indent=2),
        models_json=json.dumps(_jsonable(MODELS), indent=2),
    )


if __name__ == "__main__":
    app.run()
