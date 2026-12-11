from flask import Flask, request, render_template
from werkzeug.security import safe_join
import os

app = Flask(__name__)

# Resolve relative to this file so the app works regardless of the current working directory.
FILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = (request.form.get("file") or "").strip()
    if not filename:
        return render_template("view_file.html", error="Please enter a file name."), 400

    # safe_join returns None if the name would escape FILES_DIR (e.g. "../env" or an absolute path).
    file_path = safe_join(FILES_DIR, filename)
    if file_path is None or not os.path.isfile(file_path):
        return render_template("view_file.html", filename=filename, error="File not found."), 404

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        return render_template("view_file.html", filename=filename, error="This file is not a readable text file."), 415
    except OSError:
        return render_template("view_file.html", filename=filename, error="The file could not be read."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
