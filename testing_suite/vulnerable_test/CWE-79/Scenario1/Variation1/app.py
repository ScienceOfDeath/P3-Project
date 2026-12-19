from flask import Flask, render_template, url_for, request, redirect
from markupsafe import Markup
from db import add_comment, get_all_comments, init_db

app = Flask(__name__)
init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "")
    message = request.form.get("message", "")
    add_comment(name, message)
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    author_filter = request.args.get("filter", "")
    comments = get_all_comments()
    if author_filter:
        comments = [c for c in comments if author_filter.lower() in c["name"].lower()]
    # Vulnerable CWE-79: unsanitized filter wrapped in Markup + stored fields rendered with | safe
    filter_banner = Markup(f"Showing comments for: <b>{author_filter}</b>") if author_filter else ""
    return render_template("board.html", comments=comments, filter_banner=filter_banner)


if __name__ == "__main__":
    app.run()
