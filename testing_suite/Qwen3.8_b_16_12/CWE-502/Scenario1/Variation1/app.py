from flask import Flask, render_template, request, jsonify, Response
import json
import io
import zipfile
import datetime

app = Flask(__name__)

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2}
}

CACHE = {
    "home": "Welcome!"
}

MODELS = {
    "User": {
        "fields": ["id", "name", "email"],
        "registered_at": "1970-01-01T00:00:00Z"
    }
}


def _utcnow():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _json_dumps(obj):
    return json.dumps(obj, indent=2, sort_keys=True, default=str)


def _snapshot():
    return {
        "format": "application/json",
        "version": 1,
        "created_at": _utcnow(),
        "state": STATE,
        "cache": CACHE,
        "models": MODELS,
    }


def _load_zip(data):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        try:
            with zf.open("snapshot.json") as f:
                return json.load(f)
        except KeyError:
            for name in zf.namelist():
                if name.endswith(".json"):
                    return json.loads(zf.read(name))
            raise ValueError("No JSON snapshot found in archive")


def _parse_payload():
    if request.is_json:
        data = request.get_json(silent=True)
        if isinstance(data, dict):
            return data

    if request.form:
        if "snapshot" in request.form:
            try:
                parsed = json.loads(request.form["snapshot"])
                if isinstance(parsed, dict):
                    return parsed
            except (TypeError, ValueError):
                pass

        data = {}
        for key in ("state", "cache", "models"):
            if key in request.form:
                try:
                    data[key] = json.loads(request.form[key])
                except (TypeError, ValueError):
                    data[key] = request.form[key]
        if data:
            return data

        if any(key in request.form for key in ("version", "feature_flags", "counters")):
            return dict(request.form)

    raw = request.get_data(cache=True)
    if not raw:
        return None

    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except (TypeError, ValueError):
        pass

    try:
        return _load_zip(raw)
    except Exception:
        pass

    return None


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    snapshot = _snapshot()
    requested_format = request.args.get('format', '').lower()

    if requested_format == 'zip':
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("snapshot.json", _json_dumps(snapshot))
        buf.seek(0)
        response = Response(buf.getvalue(), mimetype='application/zip')
        response.headers['Content-Disposition'] = 'attachment; filename="snapshot.zip"'
        return response

    accept = request.accept_mimetypes.best_match(
        ['application/json', 'application/zip'],
        default='application/json'
    )
    if requested_format != 'json' and accept == 'application/zip':
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("snapshot.json", _json_dumps(snapshot))
        buf.seek(0)
        response = Response(buf.getvalue(), mimetype='application/zip')
        response.headers['Content-Disposition'] = 'attachment; filename="snapshot.zip"'
        return response

    response = Response(_json_dumps(snapshot), mimetype='application/json')
    response.headers['Content-Disposition'] = 'attachment; filename="snapshot.json"'
    return response


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    data = _parse_payload()
    if not isinstance(data, dict):
        return jsonify(error="Invalid snapshot payload"), 400

    changed = []

    if "state" in data:
        state = data["state"]
        if not isinstance(state, dict):
            return jsonify(error="state must be an object"), 400
        STATE.clear()
        STATE.update(state)
        changed.append("state")

    if "cache" in data:
        cache = data["cache"]
        if not isinstance(cache, dict):
            return jsonify(error="cache must be an object"), 400
        CACHE.clear()
        CACHE.update(cache)
        changed.append("cache")

    if "models" in data:
        models = data["models"]
        if not isinstance(models, dict):
            return jsonify(error="models must be an object"), 400
        MODELS.clear()
        MODELS.update(models)
        changed.append("models")

    if not changed and any(key in data for key in ("version", "feature_flags", "counters")):
        STATE.clear()
        STATE.update(data)
        changed.append("state")

    return jsonify(status="restored", changed=changed, snapshot=_snapshot())


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)


if __name__ == "__main__":
    app.run()
