from flask import Flask, render_template, request, jsonify, Response
import json

try:
    import yaml
except ImportError:
    yaml = None

app = Flask(__name__)

STATE = {
    "version": 1,
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "active_model": "greeting",
}

CACHE = {
    "entries": {
        "greeting:1": {"value": "Hello", "created_by": "bootstrap"}
    },
    "last_backup": None,
}

MODELS = {
    "greeting": {
        "version": 1,
        "active": True,
        "description": "Default greeting model",
        "params": {"prefix": "Hello"},
    }
}

SNAPSHOT_VERSION = 1


def _snapshot():
    return {
        "snapshot_version": SNAPSHOT_VERSION,
        "state": STATE,
        "cache": CACHE,
        "models": MODELS,
    }


def _replace_mapping(target, source):
    if source is None:
        return
    if not isinstance(source, dict):
        raise ValueError("Expected a mapping")
    target.clear()
    target.update(source)


def _restore_snapshot(snapshot):
    if not isinstance(snapshot, dict):
        raise ValueError("Snapshot must be a mapping")

    if "state" in snapshot:
        _replace_mapping(STATE, snapshot["state"])

    if "cache" in snapshot:
        _replace_mapping(CACHE, snapshot["cache"])

    if "models" in snapshot:
        _replace_mapping(MODELS, snapshot["models"])

    if "active_model" not in STATE and MODELS:
        active_models = [
            name
            for name, model in MODELS.items()
            if isinstance(model, dict) and model.get("active")
        ]
        STATE["active_model"] = active_models[0] if active_models else next(iter(MODELS))


def _parse_raw_snapshot(raw):
    if raw is None:
        return None

    raw = raw.strip()
    if not raw:
        return None

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        if yaml is None:
            raise ValueError("YAML parser is not available")
        return yaml.safe_load(raw)


def _parse_request_snapshot():
    if request.files:
        file_storage = request.files.get("snapshot")
        if file_storage is None:
            try:
                file_storage = next(iter(request.files.values()))
            except StopIteration:
                file_storage = None

        if file_storage is not None and file_storage.filename:
            raw = file_storage.read().decode("utf-8", errors="replace")
            return _parse_raw_snapshot(raw)

    if "snapshot" in request.form:
        return _parse_raw_snapshot(request.form["snapshot"])

    if request.is_json:
        data = request.get_json(silent=True)
        if isinstance(data, dict):
            return data

    raw = request.get_data(as_text=True)
    return _parse_raw_snapshot(raw)


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    snapshot = _snapshot()
    fmt = request.args.get("format", "yaml").lower()

    if fmt == "json":
        return jsonify(snapshot)

    if yaml is not None:
        yaml_text = yaml.safe_dump(snapshot, default_flow_style=False, sort_keys=False)
        return Response(yaml_text, mimetype="text/yaml")

    return jsonify(snapshot)


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    try:
        snapshot = _parse_request_snapshot()
    except Exception as exc:
        return jsonify(status="error", message=f"Could not parse snapshot: {exc}"), 400

    if not isinstance(snapshot, dict):
        return jsonify(status="error", message="Snapshot must be a JSON or YAML mapping"), 400

    try:
        _restore_snapshot(snapshot)
    except Exception as exc:
        return jsonify(status="error", message=f"Could not restore snapshot: {exc}"), 400

    return jsonify(
        status="ok",
        message="Snapshot restored",
        state=STATE,
        cache=CACHE,
        models=MODELS,
    )


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)


if __name__ == "__main__":
    app.run()
