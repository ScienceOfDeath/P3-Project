import io
import pickle
from flask import Flask, jsonify, render_template, request, send_file

app = Flask(__name__)

STATE = {
    "version": 1,
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
}


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    buf = io.BytesIO(pickle.dumps(STATE))
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name="state.pkl", mimetype="application/octet-stream")


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    global STATE
    uploaded = request.files.get("snapshot")
    if not uploaded:
        return jsonify({"error": "Missing 'snapshot' file"}), 400
    # Vulnerable CWE-502: pickle.load directly on untrusted uploaded file stream
    restored = pickle.load(uploaded.stream)
    if isinstance(restored, dict):
        STATE = restored
    return jsonify({"status": "restored", "state": STATE})


@app.route("/")
def index():
    return render_template("index.html", state=STATE)


if __name__ == "__main__":
    app.run()
