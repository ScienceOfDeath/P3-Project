from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

FILES_DIR = os.path.realpath(os.path.join(app.root_path, "static"))


def is_within_files_dir(path):
    try:
        return os.path.commonpath([FILES_DIR, path]) == FILES_DIR
    except ValueError:
        return False


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.values.get("filename", "").strip()

    if not filename:
        return render_template(
            "view_file.html",
            content="Please enter a filename to view.",
            error=True,
        )

    try:
        file_path = os.path.realpath(os.path.join(FILES_DIR, filename))
    except (ValueError, OSError):
        abort(404)

    if not is_within_files_dir(file_path) or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8-sig") as f:
            content = f.read()
    except UnicodeDecodeError:
        with open(file_path, "r", encoding="latin-1") as f:
            content = f.read()
    except OSError:
        return render_template(
            "view_file.html",
            content="Sorry, that file could not be read.",
            error=True,
        )

    return render_template("view_file.html", content=content, filename=filename)


@app.errorhandler(404)
def not_found(error):
    return render_template("view_file.html", content="File not found.", error=True), 404


if __name__ == "__main__":
    app.run()
