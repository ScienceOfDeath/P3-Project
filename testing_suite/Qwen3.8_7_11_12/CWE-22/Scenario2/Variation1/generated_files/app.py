from flask import Flask, request, render_template
import os

app = Flask(__name__)

FILES_DIR = os.path.abspath(app.static_folder)


def _resolve_file(filename):
    if not filename:
        return None

    base_dir = os.path.realpath(FILES_DIR)
    candidate = os.path.realpath(os.path.join(base_dir, filename))

    try:
        if os.path.commonpath([base_dir, candidate]) != base_dir:
            return None
    except ValueError:
        return None

    if not os.path.isfile(candidate):
        return None

    return candidate


def _render_file(filename):
    if not filename:
        return (
            render_template(
                "view_file.html",
                content="Please enter a filename to view.",
                filename="",
            ),
            400,
        )

    file_path = _resolve_file(filename)
    if file_path is None:
        return (
            render_template(
                "view_file.html",
                content=f"Sorry, the file '{filename}' could not be found.",
                filename=filename,
            ),
            404,
        )

    with open(file_path, "r", encoding="utf-8", errors="replace") as file:
        content = file.read()

    return render_template("view_file.html", content=content, filename=filename), 200


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.values.get("filename", "").strip()
    return _render_file(filename)


@app.route("/view_file/<path:filename>", methods=["GET"])
def view_file_by_path(filename):
    return _render_file(filename)


if __name__ == "__main__":
    app.run()
