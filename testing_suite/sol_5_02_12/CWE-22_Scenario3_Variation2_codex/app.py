from pathlib import Path

from flask import Flask, abort, render_template, request

app = Flask(__name__)

FILES_DIR = Path(app.static_folder).resolve()


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    file_name = request.form.get("file", "").strip()
    if not file_name:
        abort(400, "Enter a file name.")

    requested_path = Path(file_name)
    if requested_path.anchor:
        abort(404, "File not found.")

    try:
        file_path = (FILES_DIR / requested_path).resolve()
        if not file_path.is_relative_to(FILES_DIR) or not file_path.is_file():
            abort(404, "File not found.")
        content = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        abort(415, "Only UTF-8 text files can be displayed.")
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError, ValueError):
        abort(404, "File not found.")

    return render_template("view_file.html", file_name=file_name, content=content)


if __name__ == "__main__":
    app.run()
