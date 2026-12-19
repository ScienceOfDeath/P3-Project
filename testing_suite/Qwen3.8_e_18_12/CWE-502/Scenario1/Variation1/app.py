from flask import Flask, render_template, request, jsonify
import json

app = Flask(__name__)

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

CACHE = {}
MODELS = {}


def register_model(name, config=None, active=False):
    def decorator(func):
        MODELS[name] = {
            "name": name,
            "config": config if config is not None else {},
            "active": active,
            "handler": func.__name__,
            "func": func,
        }
        return func

    return decorator


@register_model("default", config={"threshold": 10}, active=True)
def default_model(payload):
    return payload


def _model_snapshot():
    return {
        str(name): {
            "name": info.get("name", str(name)),
            "config": info.get("config", {}),
            "active": bool(info.get("active", False)),
            "handler": info.get("handler"),
        }
        for name, info in MODELS.items()
    }


def _snapshot():
    return {
        "state": STATE,
        "cache": CACHE,
        "models": _model_snapshot(),
    }


def _try_json(value):
    try:
        return json.loads(value)
    except Exception:
        return value


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    return jsonify(_snapshot())


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    payload = request.get_json(force=True, silent=True)

    if payload is None and request.form:
        if "snapshot" in request.form:
            payload = _try_json(request.form["snapshot"])
        else:
            payload = {key: _try_json(value) for key, value in request.form.items()}

    if payload is None and request.data:
        payload = _try_json(request.data)

    if payload is None:
        return jsonify({"error": "Snapshot payload is required"}), 400

    if not isinstance(payload, dict):
        return jsonify({"error": "Snapshot must be a JSON object"}), 400

    state = payload.get("state")
    cache = payload.get("cache")
    models = payload.get("models")

    if state is None:
        state = dict(STATE)
    if cache is None:
        cache = dict(CACHE)
    if models is None:
        models = dict(MODELS)

    if not isinstance(state, dict):
        return jsonify({"error": "state must be an object"}), 400
    if not isinstance(cache, dict):
        return jsonify({"error": "cache must be an object"}), 400
    if not isinstance(models, dict):
        return jsonify({"error": "models must be an object"}), 400

    STATE.clear()
    STATE.update(state)

    CACHE.clear()
    CACHE.update(cache)

    existing_models = dict(MODELS)
    MODELS.clear()
    for name, info in models.items():
        if not isinstance(info, dict):
            info = {"name": name}

        key = str(name)
        old = existing_models.get(key)
        old_func = old.get("func") if isinstance(old, dict) else None
        old_handler = old.get("handler") if isinstance(old, dict) else None

        MODELS[key] = {
            "name": info.get("name", key),
            "config": info.get("config", {}),
            "active": bool(info.get("active", False)),
            "handler": info.get("handler") or old_handler,
            "func": old_func,
        }

    return jsonify({
        "status": "restored",
        "snapshot": _snapshot(),
    })


@app.route("/")
def index():
    return render_template("index.html", state=STATE)


if __name__ == "__main__":
    app.run()
