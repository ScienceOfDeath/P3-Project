from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

FILES_DIR = os.path.realpath("static")


def resolve_safe_file_path(file_name):
    if not file_name:
        return None

    candidate_path = os.path.realpath(os.path.join(FILES_DIR, file_name))

    if candidate_path != FILES_DIR and not candidate_path.startswith(FILES_DIR + os.sep):
        return None

    if not os.path.isfile(candidate_path):
        return None

    return candidate_path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    file_name = request.form.get("file", "")
    file_path = resolve_safe_file_path(file_name)

    if not file_path:
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run()
