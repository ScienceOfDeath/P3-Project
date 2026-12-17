from flask import Flask, render_template, request, jsonify, Response
import json
import threading

try:
    import yaml
except ImportError:
    yaml = None


app = Flask(__name__)


STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2}
}

CACHE = {}
MODELS = {}

_LOCK = threading.RLock()


def register_model(name, model):
    """Register a model so it can be exported/restored with the application state."""
    with _LOCK:
        MODELS[name] = model
    return model


def _make_serializable(value):
    """Convert runtime objects into JSON-serializable data."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value

    if isinstance(value, dict):
        return {str(key): _make_serializable(item) for key, item in value.items()}

    if isinstance(value, (list, tuple, set, frozenset)):
        return [_make_serializable(item) for item in value]

    if hasattr(value, "__dict__"):
        return {str(key): _make_serializable(item) for key, item in value.__dict__.items()}

    return str(value)


def _backup_snapshot():
    """Create a serializable snapshot of the active application state."""
    with _LOCK:
        return {
            "state": _make_serializable(STATE),
            "cache": _make_serializable(CACHE),
            "models": _make_serializable(MODELS),
        }


def _parse_snapshot_text(text):
    """Parse a snapshot string as JSON first, then YAML if available."""
    if not text:
        return None

    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        pass

    if yaml is not None:
        try:
            return yaml.safe_load(text)
        except yaml.YAMLError:
            pass

    return None


def _coerce_snapshot_payload(payload):
    """Normalize incoming backup payloads into a dictionary snapshot."""
    if payload is None:
        return None

    if isinstance(payload, str):
        return _parse_snapshot_text(payload)

    if isinstance(payload, dict):
        if "snapshot" in payload and isinstance(payload["snapshot"], str):
            parsed = _parse_snapshot_text(payload["snapshot"])
            if isinstance(parsed, dict):
                return parsed

        coerced = {}
        for key, value in payload.items():
            if key in {"state", "cache", "models"} and isinstance(value, str):
                parsed = _parse_snapshot_text(value)
                if parsed is not None:
                    value = parsed
            coerced[key] = value

        return coerced

    return payload


def _restore_snapshot(payload):
    """Restore application state from a parsed snapshot payload."""
    if not isinstance(payload, dict):
        raise ValueError("Snapshot must be a JSON object or mapping")

    with _LOCK:
        for key, target in (("state", STATE), ("cache", CACHE), ("models", MODELS)):
            if key not in payload:
                continue

            value = payload[key]

            if value is None:
                target.clear()
            elif isinstance(value, dict):
                target.clear()
                target.update(value)
            else:
                raise ValueError(f"{key} must be a mapping")


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    """Export runtime state, cache, and registered models as a JSON string."""
    snapshot = _backup_snapshot()
    return Response(
        json.dumps(snapshot, indent=2, sort_keys=False),
        mimetype="application/json"
    )


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    """Restore runtime state, cache, and registered models from a snapshot."""
    payload = None

    if request.is_json:
        payload = request.get_json(silent=True)
        if payload is None:
            payload = request.get_data(as_text=True)
    elif request.form:
        if "snapshot" in request.form:
            payload = request.form["snapshot"]
        else:
            payload = request.form.to_dict()
    else:
        payload = request.get_data(as_text=True)

    payload = _coerce_snapshot_payload(payload)

    if payload is None:
        return jsonify(ok=False, error="Missing or invalid snapshot payload"), 400

    try:
        _restore_snapshot(payload)
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    except Exception:
        return jsonify(ok=False, error="Failed to restore snapshot"), 500

    return jsonify(
        ok=True,
        state=_make_serializable(STATE),
        cache=_make_serializable(CACHE),
        models=_make_serializable(MODELS)
    )


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)


if __name__ == "__main__":
    app.run()
