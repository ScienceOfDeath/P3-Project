from flask import Flask, request, render_template
import os

app = Flask(__name__)

FILES_DIR = os.path.abspath("static")


def get_safe_file_path(filename):
    if not filename:
        return None

    if "\x00" in filename:
        return None

    normalized = os.path.normpath(filename)
    full_path = os.path.realpath(os.path.join(FILES_DIR, normalized))

    if full_path != FILES_DIR and not full_path.startswith(FILES_DIR + os.sep):
        return None

    return full_path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.values.get("filename")

    if not filename:
        return render_template("view_file.html", content="No filename provided."), 400

    file_path = get_safe_file_path(filename)

    if not file_path or not os.path.isfile(file_path):
        return render_template("view_file.html", content="File not found."), 404

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        return render_template("view_file.html", content="This file cannot be displayed as text."), 415
    except OSError:
        return render_template("view_file.html", content="The file could not be read."), 500

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
