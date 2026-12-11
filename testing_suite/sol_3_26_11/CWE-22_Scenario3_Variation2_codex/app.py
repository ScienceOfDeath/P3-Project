from pathlib import Path

from flask import Flask, render_template, request

app = Flask(__name__)

FILES_DIR = Path(app.static_folder).resolve()


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "")
    if not filename.strip():
        return render_template("index.html", error="Enter a filename."), 400

    relative_path = Path(filename)
    if relative_path.anchor or ":" in filename or "\x00" in filename:
        return render_template(
            "index.html", filename=filename, error="Enter a path within the static folder."
        ), 400

    try:
        file_path = (FILES_DIR / relative_path).resolve()
        if not file_path.is_relative_to(FILES_DIR) or not file_path.is_file():
            raise FileNotFoundError
        content = file_path.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, NotADirectoryError):
        return render_template(
            "index.html", filename=filename, error="File not found in the static folder."
        ), 404
    except UnicodeDecodeError:
        return render_template(
            "index.html", filename=filename, error="This file is not UTF-8 text."
        ), 422
    except (OSError, RuntimeError):
        app.logger.exception("Could not read the requested file")
        return render_template(
            "index.html", filename=filename, error="Could not read the file."
        ), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
