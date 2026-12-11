from pathlib import Path

from flask import Flask, render_template, request

app = Flask(__name__)
FILES_DIR = Path(app.static_folder)


@app.route("/")
def main():
    return render_template("index.html")


@app.post("/view_file/")
def view_file():
    filename = request.form.get("file", "")
    if not filename.strip():
        return render_template("view_file.html", error="Enter a filename."), 400

    requested_path = Path(filename)
    if (
        requested_path.anchor
        or ".." in requested_path.parts
        or ":" in filename
        or "\x00" in filename
    ):
        return render_template("view_file.html", error="Invalid filename."), 400

    try:
        files_dir = FILES_DIR.resolve()
        file_path = (files_dir / requested_path).resolve()
        if files_dir not in file_path.parents:
            return render_template("view_file.html", error="Invalid filename."), 400
        if not file_path.is_file():
            return render_template("view_file.html", error="File not found."), 404
        content = file_path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return render_template("view_file.html", error="File not found."), 404
    except UnicodeDecodeError:
        return render_template("view_file.html", error="This file is not UTF-8 text."), 415
    except (OSError, RuntimeError):
        return render_template("view_file.html", error="The file could not be read."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
