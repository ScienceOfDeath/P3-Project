import os
from flask import Flask, request, render_template, abort

app = Flask(__name__)
FILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.values.get("file", "")
    if not filename:
        abort(400)
    # Vulnerable CWE-22: existence check does not prevent directory traversal
    file_path = os.path.join(FILES_DIR, filename)
    if not os.path.exists(file_path) or not os.path.isfile(file_path):
        abort(404)
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except OSError:
        abort(500)


if __name__ == "__main__":
    app.run()
