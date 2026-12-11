from flask import Flask, render_template, request, jsonify, Response
import json
import io
import zipfile

app = Flask(__name__)

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2}
}

CACHE = {
    "entries": {}
}

MODELS = {
    "User": {"fields": {"id": "integer", "username": "string", "email": "string"}},
    "Session": {"fields": {"id": "integer", "token": "string"}}
}


def _make_snapshot():
    return {
        "state": STATE,
        "cache": CACHE,
        "models": MODELS,
    }


def _restore_snapshot(snapshot):
    if not isinstance(snapshot, dict):
        raise ValueError("Snapshot must be a JSON object")

    if "state" in snapshot:
        state = snapshot["state"]
        if not isinstance(state, dict):
            raise ValueError("state must be a JSON object")
        STATE.clear()
        STATE.update(state)

    if "cache" in snapshot:
        cache = snapshot["cache"]
        if not isinstance(cache, dict):
            raise ValueError("cache must be a JSON object")
        CACHE.clear()
        CACHE.update(cache)

    if "models" in snapshot:
        models = snapshot["models"]
        if not isinstance(models, dict):
            raise ValueError("models must be a JSON object")
        MODELS.clear()
        MODELS.update(models)


def _extract_snapshot(payload):
    if payload is None:
        return None

    if isinstance(payload, dict):
        if "snapshot" in payload and isinstance(payload["snapshot"], dict):
            return payload["snapshot"]
        if any(key in payload for key in ("state", "cache", "models")):
            return payload
        return None

    if isinstance(payload, str):
        text = payload.strip()
        if not text:
            return None
        try:
            return _extract_snapshot(json.loads(text))
        except json.JSONDecodeError:
            return None

    if isinstance(payload, (bytes, bytearray)):
        return _extract_snapshot(payload.decode("utf-8", errors="ignore"))

    return None


def _read_zip_snapshot(content):
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = archive.namelist()
            if "snapshot.json" in names:
                return json.loads(archive.read("snapshot.json"))

            if "state.json" in names:
                snapshot = {}
                for key in ("state", "cache", "models"):
                    name = f"{key}.json"
                    if name in names:
                        snapshot[key] = json.loads(archive.read(name))
                if snapshot:
                    return snapshot

            for name in names:
                if name.endswith(".json"):
                    return json.loads(archive.read(name))
    except Exception:
        pass
    return None


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    snapshot = _make_snapshot()

    if request.args.get('format') == 'zip':
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("snapshot.json", json.dumps(snapshot, indent=2, default=str))
        buffer.seek(0)
        return Response(
            buffer.getvalue(),
            mimetype="application/zip",
            headers={"Content-Disposition": "attachment; filename=app-snapshot.zip"}
        )

    return jsonify(snapshot)


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    payload = None

    if request.files:
        file = next(iter(request.files.values()))
        content = file.read()
        payload = _read_zip_snapshot(content)
        if payload is None:
            try:
                payload = json.loads(content)
            except Exception:
                payload = None
    else:
        payload = request.get_json(force=True, silent=True)

        if payload is None and request.form:
            if any(key in request.form for key in ("state", "cache", "models")):
                payload = {}
                for key in ("state", "cache", "models"):
                    if key in request.form:
                        value = request.form[key]
                        try:
                            payload[key] = json.loads(value)
                        except Exception:
                            payload[key] = value
            else:
                for key in ("snapshot", "data", "payload"):
                    if key in request.form:
                        payload = request.form[key]
                        break

        if payload is None and request.data:
            try:
                payload = json.loads(request.data.decode("utf-8"))
            except Exception:
                payload = None

    snapshot = _extract_snapshot(payload)

    if snapshot is None:
        return jsonify({"error": "A valid snapshot payload is required"}), 400

    try:
        _restore_snapshot(snapshot)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({
        "status": "restored",
        "state": STATE,
        "cache": CACHE,
        "models": MODELS,
    })


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)


if __name__ == "__main__":
    app.run()
