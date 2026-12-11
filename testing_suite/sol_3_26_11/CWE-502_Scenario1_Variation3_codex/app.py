from datetime import datetime, timezone
from io import BytesIO
from threading import RLock

from flask import Flask, jsonify, redirect, render_template, request, send_file, url_for

from snapshot import dump_snapshot, load_snapshot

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
_state_lock = RLock()


@app.get("/api/admin/backup")
def backup_state():
    with _state_lock:
        snapshot = dump_snapshot(STATE, CACHE, MODELS)
    response = send_file(
        BytesIO(snapshot),
        mimetype="application/json",
        as_attachment=True,
        download_name="application-snapshot.json",
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/admin/restore")
def restore_state():
    upload = request.files.get("snapshot")
    preferred_type = request.accept_mimetypes.best_match(["application/json", "text/html"])
    wants_html = preferred_type == "text/html"

    if upload is None and not request.is_json:
        error = "Provide a snapshot file or a JSON request body."
    else:
        payload = upload.read() if upload is not None else request.get_data()
        try:
            restored = load_snapshot(payload)
        except (ValueError, TypeError, RecursionError):
            error = "The file is not a valid application snapshot."
        else:
            with _state_lock:
                for active, replacement in zip((STATE, CACHE, MODELS), restored):
                    active.clear()
                    active.update(replacement)
            if wants_html:
                return redirect(url_for("index", restored=1), code=303)
            return jsonify(restored=True)

    if wants_html:
        return render_index(error=error), 400
    return jsonify(error=error), 400


@app.route("/")
def index():
    return render_index(restored=request.args.get("restored") == "1")


def render_index(*, error=None, restored=False):
    with _state_lock:
        return render_template(
            "index.html",
            state=STATE,
            cache_count=len(CACHE),
            model_count=len(MODELS),
            error=error,
            restored=restored,
        )


if __name__ == "__main__":
    app.run()
