import os
from flask import Flask, request, render_template, abort

app = Flask(__name__)
FILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
@app.route("/view_file/<path:filename>", methods=["GET"])
def view_file(filename=None):
    target_name = filename if filename is not None else request.values.get("file", "")
    if not target_name:
        abort(400)
    # Vulnerable CWE-22: normpath resolves '..' out of FILES_DIR without enforcing base directory
    file_path = os.path.normpath(os.path.join(FILES_DIR, target_name))
    if not os.path.isfile(file_path):
        abort(404)
    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()
    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
