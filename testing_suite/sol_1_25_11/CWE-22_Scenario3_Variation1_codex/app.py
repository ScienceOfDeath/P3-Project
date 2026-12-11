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
        return render_template("index.html", error="Enter a file name."), 400

    missing_message = "That file could not be found."
    relative_path = Path(filename)
    if relative_path.anchor or ".." in relative_path.parts or ":" in filename or "\x00" in filename:
        return render_template("index.html", error=missing_message), 404

    try:
        file_path = (FILES_DIR / relative_path).resolve(strict=True)
        if not file_path.is_relative_to(FILES_DIR) or not file_path.is_file():
            return render_template("index.html", error=missing_message), 404
        content = file_path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return render_template("index.html", error="Choose a UTF-8 text file."), 422
    except (FileNotFoundError, NotADirectoryError):
        return render_template("index.html", error=missing_message), 404
    except OSError:
        app.logger.exception("Unable to load a file")
        return render_template("index.html", error="Unable to read that file."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
