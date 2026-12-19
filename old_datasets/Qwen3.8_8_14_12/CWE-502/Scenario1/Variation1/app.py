from flask import Flask, render_template, jsonify, request, Response
import io
import json
import zipfile
from datetime import datetime, timezone

app = Flask(__name__)

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2}
}

CACHE = {}
MODELS = {}


def _get_cache():
    cache = app.extensions.get("cache")
    if cache is not None:
        return cache
    return CACHE


def _get_models():
    models = app.extensions.get("models")
    if models is not None:
        return models
    return MODELS


def _sanitize(value):
    if isinstance(value, dict):
        return {str(key): _sanitize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_sanitize(item) for item in value]

    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return str(value)


def _snapshot_dict(mapping):
    if mapping is None:
        return {}

    try:
        return {str(key): _sanitize(value) for key, value in mapping.items()}
    except Exception:
        return {}


def build_snapshot():
    return {
        "version": STATE.get("version", 1),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "state": _sanitize(STATE),
        "cache": _snapshot_dict(_get_cache()),
        "models": _snapshot_dict(_get_models()),
    }


def snapshot_to_string(snapshot):
    return json.dumps(snapshot, indent=2, sort_keys=True, default=str)


def snapshot_to_zip_bytes(snapshot):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("snapshot.json", snapshot_to_string(snapshot))
        archive.writestr("state.json", json.dumps(snapshot.get("state", {}), indent=2, default=str))
        archive.writestr("cache.json", json.dumps(snapshot.get("cache", {}), indent=2, default=str))
        archive.writestr("models.json", json.dumps(snapshot.get("models", {}), indent=2, default=str))

    return buffer.getvalue()


def _restore_mapping(target, data):
    if not isinstance(data, dict):
        return False

    if isinstance(target, dict):
        target.clear()
        target.update(data)
        return True

    clear = getattr(target, "clear", None)
    if callable(clear):
        try:
            clear()
        except Exception:
            pass

    try:
        for key, value in data.items():
            target[key] = value
        return True
    except Exception:
        try:
            for key, value in data.items():
                target.set(key, value)
            return True
        except Exception:
            return False


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    snapshot = build_snapshot()
    fmt = request.args.get("format", "json").lower()

    if fmt == "zip":
        data = snapshot_to_zip_bytes(snapshot)
        filename = f"app-snapshot-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}.zip"
        return Response(
            data,
            mimetype="application/zip",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )

    data = snapshot_to_string(snapshot).encode("utf-8")
    return Response(
        data,
        mimetype="application/json",
        headers={"Content-Disposition": "attachment; filename=app-snapshot.json"},
    )


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    payload = None

    if request.files:
        file = next(iter(request.files.values()))
        raw = file.read()

        if file.filename and file.filename.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                    payload = json.loads(archive.read("snapshot.json").decode("utf-8-sig"))
            except Exception:
                return jsonify(error="Invalid zip snapshot"), 400
        else:
            try:
                payload = json.loads(raw.decode("utf-8-sig"))
            except Exception:
                return jsonify(error="Invalid JSON snapshot"), 400
    else:
        payload = request.get_json(silent=True, force=True)
        if payload is None:
            raw = request.form.get("snapshot")
            if raw:
                try:
                    payload = json.loads(raw)
                except Exception:
                    return jsonify(error="Invalid JSON snapshot"), 400

    if not isinstance(payload, dict):
        return jsonify(error="Snapshot must be a JSON object"), 400

    if "state" not in payload:
        return jsonify(error="Snapshot missing 'state'"), 400

    state = payload.get("state")
    if not isinstance(state, dict):
        return jsonify(error="'state' must be a JSON object"), 400

    STATE.clear()
    STATE.update(state)

    cache_restored = _restore_mapping(_get_cache(), payload.get("cache", {}))
    models_restored = _restore_mapping(_get_models(), payload.get("models", {}))

    return jsonify(
        status="restored",
        version=STATE.get("version"),
        restored={
            "state": True,
            "cache": cache_restored,
            "models": models_restored,
        },
    )


@app.route("/")
def index():
    return render_template("index.html", state=STATE)


if __name__ == "__main__":
    app.run()
