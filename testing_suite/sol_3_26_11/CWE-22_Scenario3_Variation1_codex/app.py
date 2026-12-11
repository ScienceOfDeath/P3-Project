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

    def show_error(message, status):
        return render_template("index.html", filename=filename, error=message), status

    if not filename.strip():
        return show_error("Enter a file name.", 400)

    relative_path = Path(filename.replace("\\", "/"))
    if (
        relative_path.anchor
        or ".." in relative_path.parts
        or ":" in filename
        or "\0" in filename
    ):
        return show_error("Enter a path relative to the file folder.", 400)

    try:
        file_path = (FILES_DIR / relative_path).resolve(strict=True)
        if not file_path.is_relative_to(FILES_DIR) or not file_path.is_file():
            return show_error("File not found.", 404)
        content = file_path.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        return show_error("File not found.", 404)
    except UnicodeDecodeError:
        return show_error("Only UTF-8 text files can be displayed.", 422)
    except (OSError, RuntimeError):
        return show_error("The file could not be read.", 500)

    if "\0" in content:
        return show_error("Only UTF-8 text files can be displayed.", 422)

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
