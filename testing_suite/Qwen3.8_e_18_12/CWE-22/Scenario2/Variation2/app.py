from flask import Flask, request, render_template
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.join(BASE_DIR, "static")


def resolve_safe_file_path(filename):
    filename = os.path.basename(str(filename or "").strip())
    if not filename:
        return None

    file_path = os.path.realpath(os.path.join(FILES_DIR, filename))
    if not file_path.startswith(FILES_DIR + os.sep):
        return None

    if not os.path.isfile(file_path):
        return None

    return file_path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    try:
        filename = request.values.get("file", "").strip()

        if not filename:
            return render_template(
                "view_file.html",
                content="Please provide a file name."
            ), 400

        file_path = resolve_safe_file_path(filename)

        if file_path is None:
            return render_template(
                "view_file.html",
                content="File not found."
            ), 404

        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        return render_template("view_file.html", content=content)

    except Exception as e:
        return render_template("view_file.html", content=f"Error: {e}"), 500


if __name__ == "__main__":
    app.run()
