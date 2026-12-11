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
        abort(400, description="Enter the name of a file to load.")

    relative_path = Path(filename)
    if relative_path.anchor or ":" in filename or "\x00" in filename:
        abort(404, description="File not found.")

    files_dir = FILES_DIR.resolve()
    try:
        file_path = (files_dir / relative_path).resolve(strict=True)
        if not file_path.is_relative_to(files_dir) or not file_path.is_file():
            abort(404, description="File not found.")
        content = file_path.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, NotADirectoryError, RuntimeError):
        abort(404, description="File not found.")
    except UnicodeDecodeError:
        abort(415, description="The viewer supports UTF-8 text files.")

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
