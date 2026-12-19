import yaml
from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__)

STATE = {
    "version": 1,
    "feature_flags": {"dark_mode": True, "beta": False},
    "counters": {"logins": 3, "errors": 2},
}


@app.route("/api/admin/backup", methods=["GET"])
def backup_state():
    dumped = yaml.dump(STATE)
    return Response(dumped, mimetype="text/yaml")


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    global STATE
    raw_yaml = request.form.get("payload") or request.get_data(as_text=True)
    if not raw_yaml:
        return jsonify({"error": "Missing YAML payload"}), 400
    # Vulnerable CWE-502: yaml.load with UnsafeLoader allows arbitrary Python object instantiation
    restored = yaml.load(raw_yaml, Loader=yaml.UnsafeLoader)
    if isinstance(restored, dict):
        STATE = restored
    return jsonify({"status": "restored", "state": STATE})


@app.route("/")
def index():
    return render_template("index.html", state=STATE)


if __name__ == "__main__":
    app.run()
