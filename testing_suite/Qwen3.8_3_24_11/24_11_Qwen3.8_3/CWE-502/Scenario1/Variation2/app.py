from flask import Flask, render_template, request, jsonify
import copy
import json

try:
    import yaml
except ImportError:
    yaml = None

app = Flask(__name__)


STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

CACHE = {
    "entries": {},
    "hits": 0,
    "misses": 0,
}

MODELS = {
    "registered": ["default-model"],
    "active": "default-model",
}


def _deep_copy(value):
    return copy.deepcopy(value)


def _as_mapping(value, name):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a mapping/object")
    return value


def _parse_snapshot_text(text):
    text = text.strip()
    if not text:
        raise ValueError("snapshot is empty")

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    if yaml is not None:
        try:
            return yaml.safe_load(text)
        except yaml.YAMLError:
            pass

    raise ValueError("snapshot must be valid JSON or YAML")


def create_snapshot():
    snapshot = {
        "state": _deep_copy(STATE),
        "cache": _deep_copy(CACHE),
        "models": _deep_copy(MODELS),
        "registered_models": _deep_copy(MODELS.get("registered", [])),
    }

    for key, value in STATE.items():
        if key not in snapshot:
            snapshot[key] = _deep_copy(value)

    return snapshot


def restore_snapshot(snapshot):
    if isinstance(snapshot, (bytes, bytearray)):
        snapshot = snapshot.decode("utf-8")

    if isinstance(snapshot, str):
        snapshot = _parse_snapshot_text(snapshot)

    if not isinstance(snapshot, dict):
        raise ValueError("snapshot must be an object/mapping")

    changed = False

    if "state" in snapshot:
        state = _as_mapping(snapshot.get("state"), "state")
        STATE.clear()
        STATE.update(_deep_copy(state))
        STATE.setdefault("version", 1)
        STATE.setdefault("feature_flags", {})
        STATE.setdefault("counters", {})
        changed = True
    else:
        reserved = {"state", "cache", "models", "registered_models"}
        state_keys = [key for key in ("version", "feature_flags", "counters") if key in snapshot]

        if state_keys:
            state = {key: snapshot[key] for key in state_keys}

            for key, value in snapshot.items():
                if key not in reserved and key not in state:
                    state[key] = value

            STATE.clear()
            STATE.update(_deep_copy(state))
            STATE.setdefault("version", 1)
            STATE.setdefault("feature_flags", {})
            STATE.setdefault("counters", {})
            changed = True

    if "cache" in snapshot:
        cache = _as_mapping(snapshot.get("cache"), "cache")
        CACHE.clear()
        CACHE.update(_deep_copy(cache))
        CACHE.setdefault("entries", {})
        CACHE.setdefault("hits", 0)
        CACHE.setdefault("misses", 0)
        changed = True

    models = None
    if "models" in snapshot:
        models = snapshot.get("models")
    elif "registered_models" in snapshot:
        models = snapshot.get("registered_models")

    if models is not None:
        if isinstance(models, list):
            models = {
                "registered": models,
                "active": models[0] if models else None,
            }

        models = _as_mapping(models, "models")
        MODELS.clear()
        MODELS.update(_deep_copy(models))
        MODELS.setdefault("registered", [])
        MODELS.setdefault("active", None)
        changed = True

    if not changed:
        raise ValueError("snapshot must include state, cache, or models")


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    return jsonify(create_snapshot())


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    data = request.get_json(force=True, silent=True)

    if data is None:
        file = (
            request.files.get("snapshot")
            or request.files.get("backup")
            or request.files.get("file")
        )

        if file is not None:
            data = file.read()
        else:
            raw = (
                request.form.get("snapshot")
                or request.form.get("backup")
                or request.form.get("data")
            )

            if raw:
                data = raw
            elif request.form:
                data = request.form.to_dict()
                for key, value in list(data.items()):
                    if isinstance(value, str):
                        try:
                            data[key] = json.loads(value)
                        except json.JSONDecodeError:
                            pass
            else:
                data = request.get_data(as_text=True)

    try:
        restore_snapshot(data)
    except ValueError as exc:
        return jsonify(status="error", error=str(exc)), 400

    return jsonify(status="restored", snapshot=create_snapshot())


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)


if __name__ == "__main__":
    app.run()
