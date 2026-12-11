from pathlib import Path

from flask import Flask, abort, render_template, request

app = Flask(__name__)

FILES_DIR = (Path(app.root_path) / "static").resolve()


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "")
    if not filename.strip():
        abort(400, description="Enter a file name.")

    file_not_found = "The requested file was not found."
    requested_path = Path(filename)
    if requested_path.anchor or ":" in filename or "\0" in filename:
        abort(404, description=file_not_found)

    try:
        file_path = (FILES_DIR / requested_path).resolve()
        if not file_path.is_relative_to(FILES_DIR) or not file_path.is_file():
            abort(404, description=file_not_found)

        content = file_path.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        abort(404, description=file_not_found)
    except UnicodeDecodeError:
        abort(415, description="The viewer supports UTF-8 text files.")

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
