from pathlib import Path

from flask import Flask, abort, render_template, request

app = Flask(__name__)

FILES_DIR = Path(app.root_path) / "static"


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "")
    if not filename.strip():
        abort(400, description="Enter a file name.")

    # Use URL-style paths and reject Windows drive names and alternate streams.
    parts = filename.split("/")
    if any(part in {"", ".", ".."} for part in parts) or any(
        character in filename for character in ("\\", ":", "\x00")
    ):
        abort(404, description="File not found.")

    try:
        files_dir = FILES_DIR.resolve()
        file_path = files_dir.joinpath(*parts).resolve(strict=True)
        if not file_path.is_relative_to(files_dir) or not file_path.is_file():
            abort(404, description="File not found.")
        content = file_path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        abort(415, description="The file must contain UTF-8 text.")
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError, ValueError):
        abort(404, description="File not found.")
    except (OSError, RuntimeError):
        abort(500, description="The file could not be read.")

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
