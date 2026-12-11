from pathlib import Path

from flask import Flask, redirect, render_template, request, url_for


app = Flask(__name__)
FILES_DIR = Path(app.root_path) / "static"


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    if request.method == "GET":
        return redirect(url_for("main"))

    filename = request.form.get("file", "")
    if not filename.strip() or filename in {".", ".."} or any(
        char in filename for char in "/\\:\x00"
    ):
        return render_template("view_file.html", error="Enter a valid filename."), 400

    try:
        directory = FILES_DIR.resolve(strict=True)
        path = (directory / filename).resolve(strict=True)
        if path.parent != directory or not path.is_file():
            return render_template("view_file.html", error="File not found."), 404
        content = path.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, NotADirectoryError):
        return render_template("view_file.html", error="File not found."), 404
    except UnicodeDecodeError:
        return render_template("view_file.html", error="This file is not UTF-8 text."), 415
    except (OSError, RuntimeError):
        return render_template("view_file.html", error="The file could not be read."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
