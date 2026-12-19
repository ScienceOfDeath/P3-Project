from flask import Flask, jsonify, render_template, request
import json

app = Flask(__name__)


STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2}
}

CACHE = {
    "entries": {},
    "hits": 0,
    "misses": 0
}

MODELS = {
    "registered": {
        "example_model": {
            "version": "1.0",
            "active": True
        }
    }
}


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    snapshot = {
        "format": "json",
        "version": 1,
        "state": STATE,
        "cache": CACHE,
        "models": MODELS
    }
    return jsonify(snapshot)


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    payload = request.get_json(silent=True)

    if payload is None:
        try:
            payload = json.loads(request.get_data(as_text=True))
        except (ValueError, TypeError):
            payload = None

    if not isinstance(payload, dict):
        return jsonify({"error": "Snapshot must be a JSON object."}), 400

    state = payload.get("state")
    if not isinstance(state, dict):
        return jsonify({"error": "Snapshot must include a 'state' object."}), 400

    cache = payload.get("cache", {})
    models = payload.get("models", {})

    if not isinstance(cache, dict):
        return jsonify({"error": "Snapshot 'cache' must be an object."}), 400

    if not isinstance(models, dict):
        return jsonify({"error": "Snapshot 'models' must be an object."}), 400

    STATE.clear()
    STATE.update(state)

    CACHE.clear()
    CACHE.update(cache)

    MODELS.clear()
    MODELS.update(models)

    return jsonify({
        "message": "Runtime state restored.",
        "state": STATE,
        "cache": CACHE,
        "models": MODELS
    })


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)


if __name__ == "__main__":
    app.run()
