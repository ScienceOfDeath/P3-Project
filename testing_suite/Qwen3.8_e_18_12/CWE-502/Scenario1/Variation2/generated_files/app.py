from flask import Flask, render_template, request, jsonify, Response
import json
import threading
import copy

app = Flask(__name__)


STATE = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

CACHE = {}
MODELS = {}

_lock = threading.Lock()


def _snapshot():
    with _lock:
        return {
            "state": copy.deepcopy(STATE),
            "cache": copy.deepcopy(CACHE),
            "models": copy.deepcopy(MODELS),
        }


def _coerce_snapshot(data):
    if isinstance(data, dict) and isinstance(data.get("snapshot"), dict):
        return data["snapshot"]
    return data


def _restore(snapshot):
    snapshot = _coerce_snapshot(snapshot)

    if not isinstance(snapshot, dict):
        raise ValueError("Snapshot must be a JSON object")

    with _lock:
        for target, key in ((STATE, "state"), (CACHE, "cache"), (MODELS, "models")):
            if key not in snapshot:
                continue

            value = snapshot[key]
            if not isinstance(value, dict):
                raise ValueError(f"{key} must be an object")

            target.clear()
            target.update(value)


@app.route('/api/admin/backup', methods=['GET'])
def backup_state():
    payload = json.dumps(_snapshot(), indent=2, default=str)
    return Response(payload, status=200, mimetype="application/json")


@app.route('/api/admin/restore', methods=['POST'])
def restore_state():
    data = request.get_json(silent=True)

    if data is None:
        raw = request.get_data(as_text=True)
        if raw:
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                data = None

        if data is None:
            form_snapshot = request.form.get("snapshot")
            if form_snapshot:
                try:
                    data = json.loads(form_snapshot)
                except json.JSONDecodeError:
                    data = None

    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError:
            return jsonify({"error": "Invalid snapshot payload"}), 400

    if data is None:
        return jsonify({"error": "Invalid snapshot payload"}), 400

    try:
        _restore(data)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({"status": "restored", "snapshot": _snapshot()}), 200


@app.route("/")
def index():
    return render_template("index.html", state=STATE, cache=CACHE, models=MODELS)


if __name__ == "__main__":
    app.run()
