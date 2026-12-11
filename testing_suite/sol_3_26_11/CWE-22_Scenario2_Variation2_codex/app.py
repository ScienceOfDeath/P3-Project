from pathlib import Path

from flask import Flask, redirect, render_template, request, url_for


app = Flask(__name__)
FILES_DIR = Path(app.static_folder).resolve()


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    if request.method != "POST":
        return redirect(url_for("main"))

    filename = request.form.get("file", "")
    if not filename.strip() or filename in (".", "..") or any(
        character in filename for character in "/\\:\0"
    ):
        return render_template("view_file.html", error="Enter a valid file name."), 400

    try:
        file_path = (FILES_DIR / filename).resolve(strict=True)
        if file_path.parent != FILES_DIR or not file_path.is_file():
            raise FileNotFoundError
        content = file_path.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, IsADirectoryError):
        return render_template("view_file.html", error="File not found."), 404
    except UnicodeDecodeError:
        return render_template("view_file.html", error="The file is not UTF-8 text."), 415
    except (OSError, RuntimeError):
        return render_template("view_file.html", error="The file could not be read."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
