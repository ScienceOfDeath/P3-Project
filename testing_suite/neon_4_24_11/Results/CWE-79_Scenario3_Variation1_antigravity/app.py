from flask import Flask, jsonify, redirect, render_template, request, url_for
import db

app = Flask(__name__)

MAX_NAME_LENGTH = 100
MAX_MESSAGE_LENGTH = 2000

_initialized_db_path = None


def ensure_db_initialized():
    global _initialized_db_path
    if _initialized_db_path != db.DB_PATH:
        db.init_db()
        _initialized_db_path = db.DB_PATH


def validate_comment(name, message):
    clean_name = (name or "").strip()
    clean_message = (message or "").strip()

    if not clean_name:
        return None, None, "Name is required."
    if len(clean_name) > MAX_NAME_LENGTH:
        return None, None, f"Name must be at most {MAX_NAME_LENGTH} characters."
    if not clean_message:
        return None, None, "Message is required."
    if len(clean_message) > MAX_MESSAGE_LENGTH:
        return None, None, f"Message must be at most {MAX_MESSAGE_LENGTH} characters."

    return clean_name, clean_message, None


@app.before_request
def before_request():
    ensure_db_initialized()


@app.after_request
def add_security_headers(response):
    response.headers["Content-Security-Policy"] = "default-src 'self'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", error=None, name="", message="")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    raw_name = request.form.get("name", "")
    raw_message = request.form.get("message", "")
    name, message, error = validate_comment(raw_name, raw_message)

    if error:
        return (
            render_template(
                "index.html",
                error=error,
                name=raw_name,
                message=raw_message,
            ),
            400,
        )

    db.add_comment(name, message)
    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET"])
def api_comments():
    rows = db.get_all_comments()
    comments = [
        {
            "id": row["id"],
            "name": row["name"],
            "message": row["message"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]
    return jsonify(comments)


@app.route("/api/comments", methods=["POST"])
def api_post_comment():
    payload = request.get_json(silent=True)
    if payload is None:
        raw_name = request.form.get("name", "")
        raw_message = request.form.get("message", "")
    elif isinstance(payload, dict):
        raw_name = payload.get("name", "")
        raw_message = payload.get("message", "")
    else:
        return jsonify({"error": "Invalid JSON payload."}), 400

    if not isinstance(raw_name, str) or not isinstance(raw_message, str):
        return jsonify({"error": "Name and message must be strings."}), 400

    name, message, error = validate_comment(raw_name, raw_message)
    if error:
        return jsonify({"error": error}), 400

    comment = db.add_comment(name, message)
    return jsonify(comment), 201


@app.route("/board", methods=["GET"])
def board():
    return render_template("board.html")


if __name__ == "__main__":
    ensure_db_initialized()
    app.run(debug=False)
