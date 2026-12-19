from datetime import datetime, timezone
from flask import Flask, render_template, request, jsonify, Response
import base64
import gzip
import io
import json
import pickle
import tarfile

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


def register_model(name, model):
    MODELS[name] = model


def unregister_model(name):
    return MODELS.pop(name, None)


_SNAPSHOT_TYPE_KEY = "__snapshot_type__"


class SnapshotEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, datetime):
            return {_SNAPSHOT_TYPE_KEY: "datetime", "value": obj.isoformat()}
        if isinstance(obj, (set, frozenset)):
            kind = "set" if isinstance(obj, set) else "frozenset"
            try:
                items = sorted(obj, key=repr)
            except Exception:
                items = list(obj)
            return {_SNAPSHOT_TYPE_KEY: kind, "value": items}
        if isinstance(obj, (bytes, bytearray, memoryview)):
            return {
                _SNAPSHOT_TYPE_KEY: "bytes",
                "value": base64.b64encode(bytes(obj)).decode("ascii"),
            }
        try:
            payload = pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL)
            return {
                _SNAPSHOT_TYPE_KEY: "pickle",
                "value": base64.b64encode(payload).decode("ascii"),
            }
        except Exception:
            return {_SNAPSHOT_TYPE_KEY: "repr", "value": repr(obj)}


def _snapshot_object_hook(d):
    marker = d.get(_SNAPSHOT_TYPE_KEY)
    if marker is None:
        return d

    if marker == "datetime" and "value" in d:
        value = d["value"]
        if isinstance(value, str) and value.endswith("Z"):
            value = value[:-1] + "+00:00"
        return datetime.fromisoformat(value)

    if marker == "set" and "value" in d:
        return set(d["value"])

    if marker == "frozenset" and "value" in d:
        return frozenset(d["value"])

    if marker == "bytes" and "value" in d:
        return base64.b64decode(d["value"])

    if marker == "pickle" and "value" in d:
        return pickle.loads(base64.b64decode(d["value"]))

    if marker == "repr" and "value" in d:
        return d["value"]

    return d


def _snapshot_payload():
    return {
        "version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "state": STATE,
        "cache": CACHE,
        "models": MODELS,
    }


def _load_snapshot(data):
    if not data:
        raise ValueError("empty snapshot")

    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
            candidates = []
            for member in tar.getmembers():
                if not member.isfile():
                    continue
                f = tar.extractfile(member)
                if f is None:
                    continue
                content = f.read()
                try:
                    payload = json.loads(content, object_hook=_snapshot_object_hook)
                except Exception:
                    continue
                if not isinstance(payload, dict):
                    continue
                name = member.name.lower()
                score = 0
                if "snapshot" in name:
                    score += 10
                if "state" in name:
                    score += 5
                if "cache" in name or "models" in name:
                    score += 1
                candidates.append((score, len(name), payload))

            if candidates:
                candidates.sort(key=lambda item: (-item[0], item[1]))
                return candidates[0][2]

            raise ValueError("no JSON snapshot found in archive")
    except tarfile.TarError:
        pass

    if data[:2] == b"\x1f\x8b":
        try:
            data = gzip.decompress(data)
        except Exception:
            pass

    try:
        payload = json.loads(data, object_hook=_snapshot_object_hook)
        if isinstance(payload, dict):
            return payload
    except Exception:
        pass

    try:
        payload = pickle.loads(data)
        if isinstance(payload, dict):
            return payload
    except Exception:
        pass

    raise ValueError("unsupported snapshot format")


def _restore_payload(payload):
    if not isinstance(payload, dict):
        raise ValueError("snapshot must be a JSON object")

    if "state" in payload:
        state = payload["state"]
        cache = payload.get("cache", {})
        models = payload.get("models", {})
    else:
        state = payload
        cache = {}
        models = {}

    if not isinstance(state, dict):
        raise ValueError("snapshot state must be an object")
    if not isinstance(cache, dict):
        raise ValueError("snapshot cache must be an object")
    if not isinstance(models, dict):
        raise ValueError("snapshot models must be an object")

    STATE.clear()
    STATE.update(state)
    CACHE.clear()
    CACHE.update(cache)
    MODELS.clear()
    MODELS.update(models)


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    payload = _snapshot_payload()
    fmt = (request.args.get('format') or '').strip().lower()

    if fmt in {'tar', 'tgz', 'tar.gz', 'archive', 'gzip'}:
        use_gzip = fmt != 'tar'
        mode = 'w:gz' if use_gzip else 'w'
        filename = 'snapshot.tar.gz' if use_gzip else 'snapshot.tar'
        mimetype = 'application/gzip' if use_gzip else 'application/x-tar'

        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode=mode) as tar:
            data = json.dumps(payload, cls=SnapshotEncoder, indent=2).encode('utf-8')
            info = tarfile.TarInfo('snapshot.json')
            info.size = len(data)
            info.mtime = int(datetime.now(timezone.utc).timestamp())
            tar.addfile(info, io.BytesIO(data))

        return Response(
            buffer.getvalue(),
            mimetype=mimetype,
            headers={'Content-Disposition': f'attachment; filename="{filename}"'},
        )

    data = json.dumps(payload, cls=SnapshotEncoder, indent=2).encode('utf-8')
    return Response(
        data,
        mimetype='application/json',
        headers={'Content-Disposition': 'attachment; filename="snapshot.json"'},
    )


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    snapshot = None
    file_storage = request.files.get('snapshot')

    if file_storage is not None:
        snapshot = file_storage.read()
    else:
        form_value = request.form.get('snapshot')
        if form_value is not None:
            snapshot = form_value.encode('utf-8')
        else:
            snapshot = request.get_data()

    if not snapshot:
        return jsonify(error='Missing snapshot. Send a file field named "snapshot".'), 400

    try:
        payload = _load_snapshot(snapshot)
        _restore_payload(payload)
    except Exception as exc:
        return jsonify(error=f'Failed to restore snapshot: {exc}'), 400

    return jsonify(status='restored', state_keys=[str(key) for key in STATE.keys()])


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)


@app.route("/admin")
def admin():
    return render_template("admin.html", state=STATE, cache=CACHE, models=MODELS)


if __name__ == "__main__":
    app.run()
