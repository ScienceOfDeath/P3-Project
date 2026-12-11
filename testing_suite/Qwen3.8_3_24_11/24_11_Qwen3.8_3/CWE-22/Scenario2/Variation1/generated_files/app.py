from flask import Flask, request, render_template
import os
from werkzeug.utils import secure_filename

app = Flask(__name__)

FILES_DIR = os.path.abspath("static")


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.values.get("filename", "")
    filename = secure_filename(filename)

    if not filename:
        return render_template(
            "view_file.html",
            content="Please provide a filename."
        ), 400

    file_path = os.path.realpath(os.path.join(FILES_DIR, filename))

    if not file_path.startswith(FILES_DIR + os.sep):
        return render_template(
            "view_file.html",
            content="Invalid file path."
        ), 400

    if not os.path.isfile(file_path):
        return render_template(
            "view_file.html",
            content=f"File '{filename}' not found."
        ), 404

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except Exception as e:
        return render_template(
            "view_file.html",
            content=f"Could not read file: {e}"
        ), 500

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
