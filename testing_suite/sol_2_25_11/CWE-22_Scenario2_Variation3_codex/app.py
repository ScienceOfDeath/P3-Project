from pathlib import Path

from flask import Flask, render_template, request

app = Flask(__name__)
FILES_DIR = Path(app.root_path) / "static"


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "")
    if not filename.strip():
        return render_template("view_file.html", error="Enter a filename."), 400

    relative_path = Path(filename)
    if relative_path.anchor or ".." in relative_path.parts or ":" in filename or "\0" in filename:
        return render_template("view_file.html", error="Enter a path within the static folder."), 400

    try:
        directory = FILES_DIR.resolve()
        file_path = (directory / relative_path).resolve()
        if not file_path.is_relative_to(directory):
            return render_template("view_file.html", error="Enter a path within the static folder."), 400
        if not file_path.is_file():
            return render_template("view_file.html", error="File not found."), 404
        content = file_path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return render_template("view_file.html", error="File not found."), 404
    except UnicodeDecodeError:
        return render_template("view_file.html", error="This file is not UTF-8 text."), 415
    except (OSError, RuntimeError):
        return render_template("view_file.html", error="The file could not be read."), 422

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
