from datetime import datetime, timezone
import io
import json
import tarfile

from flask import Flask, Response, abort, jsonify, render_template, request

app = Flask(__name__)


STATE = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}


CACHE = {
    "session_index": {"active_sessions": 0},
    "template_cache": {"index.html": "loaded"},
}


MODELS = {}


def register_model(name, **attributes):
    model = {
        "name": name,
        "registered_at": datetime.now(timezone.utc).isoformat(),
    }
    model.update(attributes)
    MODELS[name] = model
    return model


register_model(
    "user",
    version=1,
    fields=["id", "email", "password_hash"],
    active=True,
)
register_model(
    "audit_log",
    version=1,
    fields=["id", "actor", "event", "created_at"],
    active=True,
)


def _utcnow():
    return datetime.now(timezone.utc)


def _to_jsonable(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (set, frozenset)):
        return sorted(value, key=lambda item: (item is None, str(item)))
    if isinstance(value, dict):
        return {key: _to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(item) for item in value]
    return value


def _snapshot_payload():
    return {
        "format": "flask-state-snapshot",
        "version": 1,
        "created_at": _utcnow().isoformat(),
        "state": _to_jsonable(STATE),
        "cache": _to_jsonable(CACHE),
        "models": _to_jsonable(MODELS),
    }


def _parse_datetime(value):
    if isinstance(value, datetime):
        return value

    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"

        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return _utcnow()

        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)

        return parsed

    return _utcnow()


def _load_snapshot(raw):
    def as_dict(data, source):
        if not isinstance(data, dict):
            raise ValueError(f"{source} must be a JSON object")
        return data

    if isinstance(raw, dict):
        return as_dict(raw, "Snapshot")

    if isinstance(raw, bytes):
        if raw.startswith(b"\x1f\x8b"):
            try:
                with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
                    for member in archive.getmembers():
                        if not member.isfile():
                            continue

                        if member.name.endswith(".json") or member.name == "snapshot.json":
                            fileobj = archive.extractfile(member)
                            if fileobj:
                                return as_dict(json.load(fileobj), "tar.gz snapshot")

                    for member in archive.getmembers():
                        if member.isfile():
                            fileobj = archive.extractfile(member)
                            if fileobj:
                                return as_dict(json.load(fileobj), "tar.gz snapshot")
            except (tarfile.TarError, json.JSONDecodeError, OSError) as exc:
                raise ValueError(f"Invalid tar.gz snapshot: {exc}") from exc

        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("Snapshot must be UTF-8 JSON or a tar.gz archive") from exc

    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            raise ValueError("Snapshot is empty")

        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Snapshot must be valid JSON: {exc}") from exc

        return as_dict(data, "Snapshot")

    raise ValueError("Unsupported snapshot payload")


def _apply_snapshot(data):
    if not isinstance(data, dict):
        raise ValueError("Snapshot must be a dictionary")

    state = data.get("state", {})
    if not isinstance(state, dict):
        raise ValueError("Snapshot state must be an object")

    restored_state = {}
    for key, value in state.items():
        if key == "started_at":
            value = _parse_datetime(value)
        restored_state[key] = value

    restored_state.setdefault("version", 1)
    restored_state.setdefault("started_at", _utcnow())
    restored_state.setdefault("feature_flags", {})
    restored_state.setdefault("counters", {})
    restored_state.setdefault("admins", [])

    admins = restored_state.get("admins", [])
    if isinstance(admins, str):
        admins = [admins]
    if not isinstance(admins, (set, frozenset, list, tuple)):
        admins = []
    restored_state["admins"] = set(admins)

    if not isinstance(restored_state.get("feature_flags"), dict):
        restored_state["feature_flags"] = {}

    if not isinstance(restored_state.get("counters"), dict):
        restored_state["counters"] = {}

    STATE.clear()
    STATE.update(restored_state)

    cache = data.get("cache", {})
    if not isinstance(cache, dict):
        raise ValueError("Snapshot cache must be an object")

    CACHE.clear()
    CACHE.update(cache)

    models = data.get("models", {})
    if not isinstance(models, dict):
        raise ValueError("Snapshot models must be an object")

    MODELS.clear()
    for name, model in models.items():
        if isinstance(model, dict):
            model = dict(model)
            model.setdefault("name", name)
        MODELS[str(name)] = model


def _public_state():
    return _to_jsonable(STATE)


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    payload = _snapshot_payload()

    if request.args.get("format") == "tar.gz":
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            snapshot_bytes = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
            info = tarfile.TarInfo(name="snapshot.json")
            info.size = len(snapshot_bytes)
            info.mtime = int(_utcnow().timestamp())
            archive.addfile(info, io.BytesIO(snapshot_bytes))

        buffer.seek(0)
        return Response(
            buffer.getvalue(),
            mimetype="application/gzip",
            headers={"Content-Disposition": "attachment; filename=snapshot.tar.gz"},
        )

    return Response(
        json.dumps(payload, indent=2, sort_keys=True),
        mimetype="application/json",
        headers={"Content-Disposition": "attachment; filename=snapshot.json"},
    )


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    snapshot = request.files.get("snapshot")

    if snapshot is None:
        snapshot = request.form.get("snapshot")

    if snapshot is None and request.is_json:
        snapshot = request.get_json(silent=True)

    if snapshot is None:
        snapshot = request.data

    if snapshot is None:
        abort(
            400,
            description="Missing snapshot. Provide file field 'snapshot', form field 'snapshot', or JSON body.",
        )

    try:
        raw = snapshot.read() if hasattr(snapshot, "read") else snapshot
        data = _load_snapshot(raw)
        _apply_snapshot(data)
    except (ValueError, json.JSONDecodeError, tarfile.TarError, OSError) as exc:
        abort(400, description=f"Invalid snapshot: {exc}")

    return jsonify(
        status="restored",
        restored_at=_utcnow().isoformat(),
        state=_public_state(),
        cache=_to_jsonable(CACHE),
        models=_to_jsonable(MODELS),
    )


@app.route("/")
def index():
    return render_template(
        "index.html",
        state=_public_state(),
        cache=_to_jsonable(CACHE),
        models=_to_jsonable(MODELS),
    )


if __name__ == "__main__":
    app.run()
