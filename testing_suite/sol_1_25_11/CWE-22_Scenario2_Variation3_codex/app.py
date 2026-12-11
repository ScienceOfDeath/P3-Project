from pathlib import Path

from flask import Flask, render_template, request

app = Flask(__name__)

FILES_DIR = Path(app.root_path) / "static"


@app.route("/")
def main():
    return render_template("index.html")


@app.post("/view_file/")
def view_file():
    filename = request.form.get("file", "")
    if not filename.strip():
        return render_template("view_file.html", error="Enter a filename."), 400

    if filename in {".", ".."} or any(char in filename for char in "/\\:\0"):
        return render_template("view_file.html", error="Enter a filename without a path."), 400

    try:
        directory = FILES_DIR.resolve()
        file_path = (directory / filename).resolve()
        if file_path.parent != directory or not file_path.is_file():
            return render_template("view_file.html", error="File not found."), 404

        content = file_path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return render_template("view_file.html", error="File not found."), 404
    except UnicodeDecodeError:
        return render_template("view_file.html", error="This file is not UTF-8 text."), 422
    except (OSError, RuntimeError):
        return render_template("view_file.html", error="The file could not be read."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
