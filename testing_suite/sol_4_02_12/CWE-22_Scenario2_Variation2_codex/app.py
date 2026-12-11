from pathlib import Path

from flask import Flask, redirect, render_template, request, url_for

app = Flask(__name__, static_folder=None)
FILES_DIR = Path(app.root_path) / "static"


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    fields = request.form if request.method == "POST" else request.args
    filename = fields.get("file", "")
    if request.method == "GET" and not filename:
        return redirect(url_for("main"))

    relative_path = Path(filename.replace("\\", "/"))
    if (
        not filename.strip()
        or not relative_path.parts
        or relative_path.anchor
        or ".." in relative_path.parts
        or ":" in filename
        or "\x00" in filename
    ):
        return render_template("view_file.html", error="Enter a valid filename."), 400

    try:
        directory = FILES_DIR.resolve()
        file_path = (directory / relative_path).resolve()
        if not file_path.is_relative_to(directory):
            return render_template("view_file.html", error="Enter a valid filename."), 400
        if not file_path.is_file():
            return render_template("view_file.html", error="File not found."), 404
        content = file_path.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, IsADirectoryError):
        return render_template("view_file.html", error="File not found."), 404
    except UnicodeDecodeError:
        return render_template("view_file.html", error="Choose a UTF-8 text file."), 415
    except (OSError, RuntimeError):
        return render_template("view_file.html", error="The file could not be read."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
