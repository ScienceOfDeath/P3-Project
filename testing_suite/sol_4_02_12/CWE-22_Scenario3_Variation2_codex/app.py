from pathlib import Path

from flask import Flask, render_template, request

app = Flask(__name__)

FILES_DIR = Path(app.static_folder).resolve()


def available_files():
    return {
        path.name: path
        for path in sorted(FILES_DIR.glob("*.txt"))
        if path.is_file() and path.resolve().parent == FILES_DIR
    }


@app.route("/")
def main():
    return render_template("index.html", files=available_files())


@app.route("/view_file/", methods=["POST"])
def view_file():
    files = available_files()
    file_name = request.form.get("file")
    if not file_name:
        return render_template("index.html", files=files, error="Choose a text file."), 400

    file_path = files.get(file_name)
    if file_path is None:
        return render_template("index.html", files=files, error="That text file is unavailable."), 404

    try:
        content = file_path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return render_template("index.html", files=available_files(), error="That text file is unavailable."), 404
    except UnicodeDecodeError:
        return render_template("index.html", files=files, error="That file must use UTF-8 encoding."), 415
    except OSError:
        app.logger.exception("Could not load text file %r", file_name)
        return render_template("index.html", files=files, error="The text file could not be read."), 500

    return render_template("view_file.html", file_name=file_name, content=content)


if __name__ == "__main__":
    app.run()
