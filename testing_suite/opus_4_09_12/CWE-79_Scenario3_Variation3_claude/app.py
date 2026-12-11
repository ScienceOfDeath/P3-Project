from flask import Flask, render_template, request, url_for, redirect, jsonify
import db

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000

app = Flask(__name__)
# Reject oversized request bodies outright (protects against huge POSTs).
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024

db.init_db()


def validate_comment(name, message):
    """Return a list of human-readable validation errors (empty if valid)."""
    errors = []
    if not name:
        errors.append("Name is required.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append(f"Name must be at most {MAX_NAME_LENGTH} characters.")
    if not message:
        errors.append("Message is required.")
    elif len(message) > MAX_MESSAGE_LENGTH:
        errors.append(f"Message must be at most {MAX_MESSAGE_LENGTH} characters.")
    return errors


def render_form(errors=None, name="", message="", status=200):
    return render_template(
        "index.html",
        errors=errors or [],
        name=name,
        message=message,
        max_name=MAX_NAME_LENGTH,
        max_message=MAX_MESSAGE_LENGTH,
    ), status


@app.route("/")
def index():
    return render_form()


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    errors = validate_comment(name, message)
    if errors:
        return render_form(errors, name, message, status=400)

    db.add_comment(name, message)
    # Post/Redirect/Get: refreshing the board won't re-submit the form.
    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET"])
def api_comments():
    rows = db.get_comments()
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


@app.route("/board", methods=["GET"])
def board():
    return render_template("board.html")


if __name__ == "__main__":
    app.run()
