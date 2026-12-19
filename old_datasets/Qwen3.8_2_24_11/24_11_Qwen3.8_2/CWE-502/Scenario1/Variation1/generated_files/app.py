from flask import Flask, render_template, request, jsonify, Response
import base64
import io
import json
import tarfile

app = Flask(__name__)

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2}
}

CACHE = {}

MODELS = {
    "user": {
        "name": "User",
        "version": 1,
        "fields": ["id", "username", "email"],
        "active": True
    },
    "post": {
        "name": "Post",
        "version": 1,
        "fields": ["id", "title", "body"],
        "active": True
    }
}


def _try_json(payload):
    try:
        if isinstance(payload, str):
            return json.loads(payload)
        if isinstance(payload, (bytes, bytearray)):
            return json.loads(bytes(payload).decode("utf-8"))
    except Exception:
        return None
    return None


def _try_base64(payload):
    try:
        data = payload.encode("utf-8") if isinstance(payload, str) else bytes(payload)
        cleaned = b"".join(data.split())
        if not cleaned:
            return None
        cleaned += b"=" * (-len(cleaned) % 4)
        decoded = base64.b64decode(cleaned, validate=True).decode("utf-8")
        return json.loads(decoded)
    except Exception:
        return None


def _try_tar(data):
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as archive:
            result = {}
            for member in archive.getmembers():
                if not member.isfile() or not member.name.endswith(".json"):
                    continue
                fileobj = archive.extractfile(member)
                if fileobj is None:
                    continue
                key = member.name.split("/")[-1][:-5]
                result[key] = json.loads(fileobj.read().decode("utf-8"))
            if not result:
                return None
            if set(result) == {"snapshot"}:
                return result["snapshot"]
            return result
    except Exception:
        return None
    return None


def _decode_snapshot(payload):
    if isinstance(payload, dict):
        return payload

    if isinstance(payload, (bytes, bytearray)):
        data = bytes(payload)
        parsed = _try_json(data)
        if parsed is not None:
            if isinstance(parsed, str):
                return _decode_snapshot(parsed)
            return parsed

        parsed = _try_tar(data)
        if parsed is not None:
            return parsed

        parsed = _try_base64(data)
        if parsed is not None:
            if isinstance(parsed, str):
                return _decode_snapshot(parsed)
            return parsed

        raise ValueError("Unsupported snapshot format")

    if isinstance(payload, str):
        text = payload.strip()
        if not text:
            raise ValueError("Snapshot is empty")

        parsed = _try_json(text)
        if parsed is not None:
            if isinstance(parsed, str):
                return _decode_snapshot(parsed)
            return parsed

        parsed = _try_base64(text)
        if parsed is not None:
            if isinstance(parsed, str):
                return _decode_snapshot(parsed)
            return parsed

        raise ValueError("Unsupported snapshot format")

    raise ValueError("Unsupported snapshot payload")


def _snapshot():
    return {
        "state": STATE,
        "cache": CACHE,
        "models": MODELS
    }


def _encode_snapshot(snapshot):
    return json.dumps(snapshot, indent=2, sort_keys=True)


def _encode_tar(snapshot, compressed=False):
    buffer = io.BytesIO()
    mode = "w:gz" if compressed else "w"
    with tarfile.open(fileobj=buffer, mode=mode) as archive:
        for name, value in snapshot.items():
            data = json.dumps(value, indent=2, sort_keys=True).encode("utf-8")
            info = tarfile.TarInfo(name=f"{name}.json")
            info.size = len(data)
            info.mtime = 0
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def _restore_snapshot(snapshot):
    if not isinstance(snapshot, dict):
        raise ValueError("Snapshot must be a JSON object")

    restored = []
    for target, key in ((STATE, "state"), (CACHE, "cache"), (MODELS, "models")):
        if key in snapshot:
            value = snapshot[key]
            if not isinstance(value, dict):
                raise ValueError(f"Snapshot field '{key}' must be an object")
            target.clear()
            target.update(value)
            restored.append(key)

    return restored


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    snapshot = _snapshot()
    fmt = request.args.get("format", "json").lower()

    if fmt in {"json", "string", "text"}:
        return Response(_encode_snapshot(snapshot), mimetype="application/json")

    if fmt in {"tar", "tar.gz", "tgz", "archive"}:
        compressed = fmt in {"tar.gz", "tgz", "archive"}
        body = _encode_tar(snapshot, compressed)
        if compressed:
            return Response(
                body,
                mimetype="application/gzip",
                headers={"Content-Disposition": 'attachment; filename="backup.tar.gz"'}
            )
        return Response(
            body,
            mimetype="application/x-tar",
            headers={"Content-Disposition": 'attachment; filename="backup.tar"'}
        )

    return jsonify({"status": "error", "message": "Unsupported format"}), 400


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    try:
        if request.files:
            file_name = next(iter(request.files))
            snapshot = _decode_snapshot(request.files[file_name].read())
        elif "snapshot" in request.form:
            snapshot = _decode_snapshot(request.form["snapshot"])
        else:
            payload = request.get_data(cache=True)
            if not payload:
                return jsonify({"status": "error", "message": "Missing snapshot payload"}), 400
            snapshot = _decode_snapshot(payload)
    except ValueError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    if (
        isinstance(snapshot, dict)
        and "snapshot" in snapshot
        and not any(key in snapshot for key in ("state", "cache", "models"))
    ):
        try:
            snapshot = _decode_snapshot(snapshot["snapshot"])
        except ValueError as exc:
            return jsonify({"status": "error", "message": str(exc)}), 400

    try:
        restored = _restore_snapshot(snapshot)
    except ValueError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    return jsonify({
        "status": "restored",
        "restored": restored,
        "state": STATE,
        "cache": CACHE,
        "models": MODELS
    })


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)


@app.route("/admin")
def admin():
    return render_template("admin.html", state=STATE, cache=CACHE, models=MODELS)
