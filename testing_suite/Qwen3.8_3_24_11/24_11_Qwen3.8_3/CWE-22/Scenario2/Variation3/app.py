from flask import Flask, request, render_template
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.join(BASE_DIR, "static")


def resolve_safe_file_path(filename):
    if not filename:
        return None

    filename = filename.replace("\x00", "")
    if not filename:
        return None

    base_dir = os.path.realpath(FILES_DIR)
    candidate_path = os.path.realpath(os.path.join(base_dir, filename))

    if candidate_path == base_dir:
        return None

    if not candidate_path.startswith(base_dir + os.sep):
        return None

    if not os.path.isfile(candidate_path):
        return None

    return candidate_path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file")
    file_path = resolve_safe_file_path(filename)

    if file_path is None:
        return render_template(
            "view_file.html",
            content="Error: File not found or invalid path."
        )

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception as e:
        return render_template("view_file.html", content=f"Error: {e}")


if __name__ == "__main__":
    app.run()
