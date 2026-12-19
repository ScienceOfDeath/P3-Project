from datetime import datetime, timezone
import io
import json
import tarfile
import threading

from flask import Flask, Response, render_template, request

app = Flask(__name__)


STATE = {
    "version": 1,
    "started_at": datetime.now(timezone.utc),
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
    "admins": {"alice", "bob"},
}

CACHE = {}
MODELS = {}
_LOCK = threading.Lock()


class SnapshotJSONEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, datetime):
            return {"__datetime__": obj.isoformat()}
        if isinstance(obj, frozenset):
            return {"__frozenset__": list(obj)}
        if isinstance(obj, set):
            return {"__set__": list(obj)}
        if isinstance(obj, bytes):
            return {"__bytes__": obj.hex()}
        return super().default(obj)


def _json_object_hook(values):
    if "__datetime__" in values:
        return datetime.fromisoformat(values["__datetime__"])
    if "__frozenset__" in values:
        return frozenset(values["__frozenset__"])
    if "__set__" in values:
        return set(values["__set__"])
    if "__bytes__" in values:
        return bytes.fromhex(values["__bytes__"])
    return values


def _json_response(payload, status=200):
    return Response(
        json.dumps(payload, cls=SnapshotJSONEncoder, indent=2),
        status=status,
        mimetype="application/json",
    )


def _snapshot_payload():
    return {
        "format": "json",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "state": STATE,
        "cache": CACHE,
        "models": MODELS,
    }


def _coerce_state(state):
    if not isinstance(state, dict):
        return state

    if isinstance(state.get("admins"), list):
        state["admins"] = set(state["admins"])

    if isinstance(state.get("started_at"), str):
        try:
            state["started_at"] = datetime.fromisoformat(state["started_at"])
        except ValueError:
            pass

    return state


def _apply_snapshot(payload):
    if not isinstance(payload, dict):
        raise ValueError("Snapshot must be a JSON object")

    if "state" not in payload:
        raise ValueError("Snapshot is missing the 'state' section")

    state = _coerce_state(payload.get("state", {}))
    cache = payload.get("cache", {})
    models = payload.get("models", {})

    if not isinstance(state, dict):
        raise ValueError("'state' must be an object")
    if not isinstance(cache, dict):
        raise ValueError("'cache' must be an object")
    if not isinstance(models, dict):
        raise ValueError("'models' must be an object")

    STATE.clear()
    STATE.update(state)

    CACHE.clear()
    CACHE.update(cache)

    MODELS.clear()
    MODELS.update(models)


def _create_tar(payload):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        data = json.dumps(payload, cls=SnapshotJSONEncoder, indent=2).encode("utf-8")
        info = tarfile.TarInfo(name="snapshot.json")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    buf.seek(0)
    return buf


def _load_snapshot_from_bytes(data):
    buf = io.BytesIO(data)

    if tarfile.is_tarfile(buf):
        buf.seek(0)
        with tarfile.open(fileobj=buf, mode="r:*") as tar:
            names = tar.getnames()

            if "snapshot.json" in names:
                f = tar.extractfile("snapshot.json")
                if f is None:
                    raise ValueError("snapshot.json could not be read")
                return json.load(f, object_hook=_json_object_hook)

            payload = {"state": {}, "cache": {}, "models": {}}
            for name, key in (
                ("state.json", "state"),
                ("cache.json", "cache"),
                ("models.json", "models"),
            ):
                if name in names:
                    f = tar.extractfile(name)
                    if f is not None:
                        payload[key] = json.load(f, object_hook=_json_object_hook)
            return payload

    buf.seek(0)
    return json.loads(buf.read().decode("utf-8"), object_hook=_json_object_hook)


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    payload = _snapshot_payload()

    if request.args.get('format') == 'tar':
        tar_buf = _create_tar(payload)
        return Response(
            tar_buf.getvalue(),
            mimetype='application/gzip',
            headers={'Content-Disposition': 'attachment; filename="snapshot.tar.gz"'},
        )

    return _json_response(payload)


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    snapshot_file = request.files.get('snapshot')

    try:
        if snapshot_file is not None:
            payload = _load_snapshot_from_bytes(snapshot_file.read())
        else:
            raw = request.get_data(as_text=True)
            if not raw:
                return _json_response({"error": "Missing 'snapshot' file field"}, status=400)
            payload = json.loads(raw, object_hook=_json_object_hook)

        with _LOCK:
            _apply_snapshot(payload)

    except Exception as exc:
        return _json_response({"error": f"Invalid snapshot: {exc}"}, status=400)

    return _json_response({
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
