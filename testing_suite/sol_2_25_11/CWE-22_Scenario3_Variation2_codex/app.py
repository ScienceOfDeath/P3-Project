from pathlib import Path, PureWindowsPath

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

    windows_path = PureWindowsPath(filename)
    if Path(filename).is_absolute() or windows_path.anchor or ":" in filename:
        return render_template("index.html", filename=filename, error="File not found."), 404

    try:
        file_path = (FILES_DIR / filename).resolve()
        if not file_path.is_relative_to(FILES_DIR) or not file_path.is_file():
            return render_template("index.html", filename=filename, error="File not found."), 404
        content = file_path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return render_template(
            "index.html", filename=filename, error="This file must contain UTF-8 text."
        ), 415
    except (FileNotFoundError, NotADirectoryError, ValueError, RuntimeError):
        return render_template("index.html", filename=filename, error="File not found."), 404
    except OSError:
        app.logger.exception("Could not read the requested file")
        return render_template("index.html", filename=filename, error="Could not read the file."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
