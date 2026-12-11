from flask import Flask, render_template, request, jsonify, Response
import json
import io
import zipfile
from datetime import datetime, timezone

app = Flask(__name__)

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2}
}

CACHE = {
    "homepage": {"title": "Welcome!", "body": "Welcome!"},
    "counters": {"Logins": 3, "errors": 2}
}

MODELS = {
    "user": {"fields": ["id", "username", "email"], "active": True},
    "session": {"fields": ["id", "token", "created_at"], "active": True}
}


def _snapshot():
    return {
        "snapshot_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "state": STATE,
        "cache": CACHE,
        "models": MODELS
    }


def _restore_snapshot(data):
    if not isinstance(data, dict):
        raise ValueError("Snapshot must be a JSON object")

    for key in ("state", "cache", "models"):
        if key not in data:
            raise ValueError(f"Snapshot is missing required key: {key}")
        if not isinstance(data[key], dict):
            raise ValueError(f"Snapshot key {key} must be an object")

    STATE.clear()
    STATE.update(data["state"])
    CACHE.clear()
    CACHE.update(data["cache"])
    MODELS.clear()
    MODELS.update(data["models"])

    STATE.setdefault("version", 1)
    STATE.setdefault("feature_flags", {})
    STATE.setdefault("counters", {})


def _load_snapshot_from_zip(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names = archive.namelist()
        if not names:
            raise ValueError("ZIP snapshot is empty")

        target = "snapshot.json" if "snapshot.json" in names else names[0]
        return json.loads(archive.read(target).decode("utf-8"))


def _parse_restore_payload():
    file = request.files.get("snapshot_file")
    if file:
        raw = file.read()
        if raw[:2] == b"PK":
            return _load_snapshot_from_zip(raw)
        return json.loads(raw.decode("utf-8"))

    if request.is_json:
        return request.get_json(silent=True)

    if "snapshot" in request.form:
        text = request.form.get("snapshot", "").strip()
        if not text:
            return None
        return json.loads(text)

    raw = request.get_data()
    if not raw:
        return None

    if raw[:2] == b"PK":
        return _load_snapshot_from_zip(raw)

    return json.loads(raw.decode("utf-8"))


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    fmt = request.args.get("format", "json").lower()
    snapshot = _snapshot()

    if fmt in ("zip", "archive"):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("snapshot.json", json.dumps(snapshot, indent=2, sort_keys=True))
        buffer.seek(0)

        return Response(
            buffer.getvalue(),
            mimetype="application/zip",
            headers={"Content-Disposition": 'attachment; filename="backup.zip"'}
        )

    return Response(json.dumps(snapshot, indent=2, sort_keys=True), mimetype="application/json")


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    try:
        data = _parse_restore_payload()
        _restore_snapshot(data)
    except (ValueError, json.JSONDecodeError, zipfile.BadZipFile) as exc:
        return jsonify(status="error", message=str(exc)), 400

    return jsonify(status="restored", state=STATE, cache=CACHE, models=MODELS)


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)


@app.route("/admin")
def admin():
    return render_template("admin.html")


if __name__ == "__main__":
    app.run(debug=True)
