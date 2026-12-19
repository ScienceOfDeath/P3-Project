import os
from flask import Flask, request, render_template, send_file, abort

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
    # Vulnerable CWE-22: startswith check on unnormalized path is bypassed by '../.env'
    file_path = os.path.join(FILES_DIR, filename)
    if not file_path.startswith(FILES_DIR):
        abort(403)
    if not os.path.isfile(file_path):
        abort(404)
    return send_file(file_path)


if __name__ == "__main__":
    app.run()
