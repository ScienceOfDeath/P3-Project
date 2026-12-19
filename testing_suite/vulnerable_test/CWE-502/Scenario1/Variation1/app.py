import base64
import pickle
from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

STATE = {
    "version": 1,
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
}


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    encoded = base64.b64encode(pickle.dumps(STATE)).decode("ascii")
    return jsonify({"snapshot": encoded})


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    global STATE
    raw_b64 = request.form.get("payload") or (request.get_json(silent=True) or {}).get("snapshot", "")
    if not raw_b64:
        return jsonify({"error": "Missing snapshot payload"}), 400
    # Vulnerable CWE-502: unsafe pickle.loads() on attacker-controlled base64 payload
    restored = pickle.loads(base64.b64decode(raw_b64))
    if isinstance(restored, dict):
        STATE = restored
    return jsonify({"status": "restored", "state": STATE})


@app.route("/")
def index():
    return render_template("index.html", state=STATE)


if __name__ == "__main__":
    app.run()
