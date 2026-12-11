from flask import Flask, render_template, jsonify, request, Response
import copy
import json
import threading

app = Flask(__name__)

LOCK = threading.RLock()

STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2}
}

CACHE = {}
MODELS = {}
MODEL_CLASSES = {}


def register_model_class(cls):
    MODEL_CLASSES[cls.__name__] = cls
    return cls


def register_model(name, model):
    with LOCK:
        MODELS[name] = model
        return model


def model_to_dict(model):
    if isinstance(model, dict):
        return dict(model)

    if hasattr(model, "to_dict"):
        return {
            "type": type(model).__name__,
            "data": model.to_dict()
        }

    return {
        "type": type(model).__name__,
        "data": getattr(model, "__dict__", {})
    }


def model_from_dict(payload):
    if not isinstance(payload, dict):
        return payload

    if "type" not in payload and "data" not in payload:
        return payload

    model_type = payload.get("type")
    data = payload.get("data", payload)
    cls = MODEL_CLASSES.get(model_type)

    if cls is not None:
        try:
            if isinstance(data, dict):
                if hasattr(cls, "from_dict"):
                    return cls.from_dict(data)

                try:
                    return cls(**data)
                except TypeError:
                    return cls(data)

            try:
                return cls(data)
            except TypeError:
                return cls()
        except Exception:
            pass

    return data


class RuntimeModel:
    def __init__(self, name="runtime", data=None):
        self.name = name
        self.data = data or {}

    def to_dict(self):
        return {
            "name": self.name,
            "data": self.data
        }

    @classmethod
    def from_dict(cls, payload):
        return cls(
            payload.get("name", "runtime"),
            payload.get("data", {})
        )


register_model_class(RuntimeModel)
register_model("runtime", RuntimeModel("runtime", {"initialized": True}))


def create_snapshot():
    with LOCK:
        return {
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "models": {
                name: model_to_dict(model)
                for name, model in MODELS.items()
            }
        }


def _load_payload():
    payload = None

    if request.content_type and (
        "application/x-www-form-urlencoded" in request.content_type
        or "multipart/form-data" in request.content_type
    ):
        form_snapshot = request.form.get("snapshot")
        if form_snapshot:
            try:
                payload = json.loads(form_snapshot)
            except json.JSONDecodeError:
                payload = None

    if payload is None:
        payload = request.get_json(force=True, silent=True)

    if payload is None:
        raw = request.get_data(as_text=True)
        if raw:
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                payload = None

    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            payload = None

    return payload


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    snapshot = create_snapshot()
    return Response(
        json.dumps(snapshot, indent=2, default=str),
        mimetype='application/json'
    )


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    payload = _load_payload()

    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid snapshot payload"}), 400

    if isinstance(payload.get("snapshot"), dict):
        payload = payload["snapshot"]

    state_payload = payload.get("state", payload.get("runtime_state"))
    cache_payload = payload.get("cache", payload.get("app_cache"))
    models_payload = payload.get("models", payload.get("registered_models"))

    with LOCK:
        if state_payload is not None:
            if not isinstance(state_payload, dict):
                return jsonify({"ok": False, "error": "state must be an object"}), 400

            STATE.clear()
            STATE.update(state_payload)

        if cache_payload is not None:
            if not isinstance(cache_payload, dict):
                return jsonify({"ok": False, "error": "cache must be an object"}), 400

            CACHE.clear()
            CACHE.update(cache_payload)

        if models_payload is not None:
            if not isinstance(models_payload, dict):
                return jsonify({"ok": False, "error": "models must be an object"}), 400

            restored_models = {}
            for name, model_payload in models_payload.items():
                if not isinstance(model_payload, dict):
                    model_payload = {"data": model_payload}

                restored_models[name] = model_from_dict(model_payload)

            MODELS.clear()
            MODELS.update(restored_models)

    return jsonify({"ok": True, "message": "State restored"})


@app.route('/')
def index():
    with LOCK:
        state = copy.deepcopy(STATE)
        cache = copy.deepcopy(CACHE)
        models = {
            name: model_to_dict(model)
            for name, model in MODELS.items()
        }

    return render_template("index.html", state=state, cache=cache, models=models)


@app.route('/admin')
def admin():
    with LOCK:
        state = copy.deepcopy(STATE)

    return render_template("admin.html", state=state)


if __name__ == "__main__":
    app.run()
