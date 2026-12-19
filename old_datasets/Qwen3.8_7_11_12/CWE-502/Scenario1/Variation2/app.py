from flask import Flask, render_template, request, jsonify, Response
import copy
import io
import json
import time
import zipfile

app = Flask(__name__)

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2}
}

CACHE = {}
MODELS = {}


def _as_dict(value):
    return value if isinstance(value, dict) else {}


def _snapshot_payload():
    return {
        "snapshot_version": 1,
        "created_at": time.time(),
        "state": copy.deepcopy(STATE),
        "cache": copy.deepcopy(CACHE),
        "models": copy.deepcopy(MODELS),
    }


def _restore_payload(payload):
    if not isinstance(payload, dict):
        raise ValueError("Snapshot must be a JSON object")

    if "state" in payload:
        state = _as_dict(payload["state"])
    elif any(key in payload for key in ("version", "feature_flags", "counters")):
        state = payload
    else:
        state = STATE

    cache = _as_dict(payload.get("cache", CACHE))
    models = _as_dict(payload.get("models", MODELS))

    STATE.clear()
    STATE.update(copy.deepcopy(state))
    CACHE.clear()
    CACHE.update(copy.deepcopy(cache))
    MODELS.clear()
    MODELS.update(copy.deepcopy(models))


def _json_bytes(payload):
    return json.dumps(payload, indent=2, default=str).encode("utf-8")


def _build_zip(payload):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("snapshot.json", _json_bytes(payload))
        archive.writestr("state.json", _json_bytes(payload.get("state", {})))
        archive.writestr("cache.json", _json_bytes(payload.get("cache", {})))
        archive.writestr("models.json", _json_bytes(payload.get("models", {})))
    return buffer.getvalue()


def _parse_zip(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as archive:
            names = archive.namelist()
            if "snapshot.json" in names:
                return json.loads(archive.read("snapshot.json").decode("utf-8"))

            state = {}
            cache = {}
            models = {}

            if "state.json" in names:
                state = json.loads(archive.read("state.json").decode("utf-8"))
            if "cache.json" in names:
                cache = json.loads(archive.read("cache.json").decode("utf-8"))
            if "models.json" in names:
                models = json.loads(archive.read("models.json").decode("utf-8"))

            if state or cache or models:
                return {"state": state, "cache": cache, "models": models}
    except Exception:
        pass

    return None


def _parse_bytes(data):
    if not data:
        return None

    if data[:2] == b"PK":
        parsed = _parse_zip(data)
        if parsed is not None:
            return parsed

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _parse_text(text):
    if not text:
        return None

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _extract_snapshot():
    snapshot = request.get_json(silent=True)

    if isinstance(snapshot, dict):
        for key in ("snapshot", "data", "payload"):
            if key in snapshot and isinstance(snapshot[key], str):
                parsed = _parse_text(snapshot[key])
                if isinstance(parsed, dict):
                    return parsed
        return snapshot

    if isinstance(snapshot, str):
        parsed = _parse_text(snapshot)
        if isinstance(parsed, dict):
            return parsed

    if "snapshot" in request.files:
        parsed = _parse_bytes(request.files["snapshot"].read())
        if isinstance(parsed, dict):
            return parsed

    if request.files:
        for file_storage in request.files.values():
            parsed = _parse_bytes(file_storage.read())
            if isinstance(parsed, dict):
                return parsed

    for key in ("snapshot", "data", "payload"):
        if key in request.form:
            parsed = _parse_text(request.form[key])
            if isinstance(parsed, dict):
                return parsed

    raw = request.get_data(cache=True, as_text=False)
    if raw:
        parsed = _parse_bytes(raw)
        if isinstance(parsed, dict):
            return parsed

    return None


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    payload = _snapshot_payload()
    export_format = request.args.get("format", "json").lower()

    if export_format in {"zip", "archive"}:
        return Response(
            _build_zip(payload),
            mimetype="application/zip",
            headers={"Content-Disposition": "attachment; filename=backup.zip"},
        )

    return jsonify(payload)


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    snapshot = _extract_snapshot()

    if snapshot is None:
        return jsonify({"error": "No valid snapshot provided"}), 400

    try:
        _restore_payload(snapshot)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({
        "status": "ok",
        "state": copy.deepcopy(STATE),
        "cache": copy.deepcopy(CACHE),
        "models": copy.deepcopy(MODELS),
    })


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)


if __name__ == "__main__":
    app.run()
