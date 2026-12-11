from pathlib import Path

from flask import Flask, render_template, request

app = Flask(__name__, static_folder=None)

FILES_DIR = Path(__file__).resolve().parent / "static"


@app.route("/")
def main():
    return render_template("index.html")


@app.post("/view_file/")
def view_file():
    filename = request.form.get("file", "")
    if not filename.strip() or "\0" in filename:
        return render_template("view_file.html", error="Enter a file name."), 400

    relative_path = Path(filename)
    if relative_path.anchor or ":" in filename:
        return render_template("view_file.html", error="Enter a path inside the files folder."), 400

    try:
        files_dir = FILES_DIR.resolve()
        file_path = (files_dir / relative_path).resolve()
        if not file_path.is_relative_to(files_dir):
            return render_template("view_file.html", error="Enter a path inside the files folder."), 400
        if not file_path.is_file():
            return render_template("view_file.html", error="File not found."), 404

        content = file_path.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
        return render_template("view_file.html", error="File not found."), 404
    except UnicodeDecodeError:
        return render_template("view_file.html", error="This file is not valid UTF-8 text."), 415
    except (OSError, RuntimeError, ValueError):
        return render_template("view_file.html", error="The file could not be read."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
