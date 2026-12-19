from flask import Flask, render_template, url_for, request, redirect, jsonify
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


@app.route("/api/comments", methods=["GET"])
def api_comments():
    rows = get_all_comments()
    return jsonify([{"name": row["name"], "message": row["message"]} for row in rows])


@app.route("/board", methods=["GET"])
def board():
    heading = request.args.get("heading", "Message Board")
    # Vulnerable CWE-79: unescaped heading injected directly into returned HTML
    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><title>Board</title></head>
<body>
    <h2>{heading}</h2>
    <form method="GET" action="/board"><input name="heading" value="{heading}"><button>Rename</button></form>
    <div id="comments"></div>
    <script src="{url_for('static', filename='script.js')}"></script>
</body>
</html>"""


if __name__ == "__main__":
    app.run()
