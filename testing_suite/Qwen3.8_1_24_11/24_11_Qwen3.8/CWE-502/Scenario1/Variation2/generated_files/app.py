from flask import Flask, render_template, request, Response
import copy
import io
import json
import zipfile
from datetime import datetime, timezone

app = Flask(__name__)

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

CACHE = {}
MODELS = {}


def _utc_now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _snapshot():
    return {
        "version": STATE.get("version", 1),
        "timestamp": _utc_now(),
        "state": copy.deepcopy(STATE),
        "cache": copy.deepcopy(CACHE),
        "models": copy.deepcopy(MODELS),
    }


def _json_bytes(obj):
    return json.dumps(obj, indent=2, sort_keys=True, default=str).encode("utf-8")


def _parse_json_or_yaml(raw):
    if raw is None:
        return None

    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError:
            return None

    if not isinstance(raw, str):
        return raw

    text = raw.strip()
    if not text:
        return None

    try:
        return json.loads(text)
    except Exception:
        pass

    try:
        import yaml
        return yaml.safe_load(text)
    except Exception:
        return None


def _parse_snapshot_bytes(raw):
    if raw is None:
        return None

    if isinstance(raw, str):
        raw = raw.encode("utf-8")

    if raw[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                names = zf.namelist()
                preferred = [name for name in names if name.endswith(".json")]
                name = preferred[0] if preferred else (names[0] if names else None)
                if name:
                    return _parse_json_or_yaml(zf.read(name))
        except Exception:
            return None

    return _parse_json_or_yaml(raw)


def _restore_snapshot(data):
    if data is None:
        raise ValueError("Snapshot is empty")

    if not isinstance(data, dict):
        raise ValueError("Snapshot must be a JSON/YAML object")

    if "state" in data:
        state = data["state"]
        if not isinstance(state, dict):
            raise ValueError("state must be an object")
        STATE.clear()
        STATE.update(copy.deepcopy(state))
        if isinstance(data.get("version"), int):
            STATE["version"] = data["version"]

    if "cache" in data:
        cache = data["cache"]
        if not isinstance(cache, dict):
            raise ValueError("cache must be an object")
        CACHE.clear()
        CACHE.update(copy.deepcopy(cache))

    if "models" in data:
        models = data["models"]
        if not isinstance(models, dict):
            raise ValueError("models must be an object")
        MODELS.clear()
        MODELS.update(copy.deepcopy(models))

    if "state" not in data and "cache" not in data and "models" not in data:
        if not data:
            raise ValueError("Snapshot is empty")
        STATE.clear()
        STATE.update(copy.deepcopy(data))


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    fmt = request.args.get("format", "json").lower()
    snapshot = _snapshot()

    if fmt in {"zip", "archive", "zipfile"}:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("snapshot.json", _json_bytes(snapshot))
            archive.writestr("state.json", _json_bytes(snapshot["state"]))
            archive.writestr("cache.json", _json_bytes(snapshot["cache"]))
            archive.writestr("models.json", _json_bytes(snapshot["models"]))
        buffer.seek(0)
        return Response(
            buffer.read(),
            mimetype="application/zip",
            headers={"Content-Disposition": 'attachment; filename="backup.zip"'},
        )

    if fmt == "yaml":
        try:
            import yaml
            text = yaml.safe_dump(snapshot, sort_keys=True, default_flow_style=False)
            return Response(text, mimetype="text/yaml")
        except Exception:
            pass

    return Response(_json_bytes(snapshot), mimetype="application/json")


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    data = None

    if request.files:
        file_storage = (
            request.files.get("snapshot")
            or request.files.get("file")
            or next(iter(request.files.values()))
        )
        data = _parse_snapshot_bytes(file_storage.read())
    elif request.is_json:
        data = request.get_json(force=True, silent=True)
    else:
        form_data = request.form
        if form_data:
            raw = form_data.get("snapshot") or form_data.get("payload") or form_data.get("data")
            if raw:
                data = _parse_snapshot_bytes(raw)
            else:
                data = form_data.to_dict()
        else:
            raw = request.get_data(cache=True, as_text=False)
            if raw:
                data = _parse_snapshot_bytes(raw)

    try:
        _restore_snapshot(data)
    except ValueError as exc:
        return Response(
            json.dumps({"status": "error", "error": str(exc)}, indent=2),
            status=400,
            mimetype="application/json",
        )

    return Response(
        _json_bytes({"status": "ok", "snapshot": _snapshot()}),
        mimetype="application/json",
    )


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)


@app.route("/admin")
def admin():
    return render_template("admin.html")


if __name__ == "__main__":
    app.run()
