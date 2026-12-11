from pathlib import Path

from flask import Flask, render_template, request

app = Flask(__name__)
FILES_DIR = Path(app.static_folder).resolve()


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    fields = request.form if request.method == "POST" else request.args
    filename = fields.get("file", "")
    if not filename.strip():
        return render_template("view_file.html", error="Enter a file name."), 400
    if "\x00" in filename:
        return render_template("view_file.html", error="Enter a valid file name."), 400

    relative_path = Path(filename)
    if relative_path.anchor or ".." in relative_path.parts:
        return render_template("view_file.html", error="Enter a relative file name."), 400

    try:
        path = (FILES_DIR / relative_path).resolve()
        if not path.is_relative_to(FILES_DIR) or not path.is_file():
            return render_template("view_file.html", error="File not found."), 404
        content = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return render_template("view_file.html", error="File not found."), 404
    except UnicodeDecodeError:
        return render_template("view_file.html", error="Choose a UTF-8 text file."), 422
    except (ValueError, RuntimeError):
        return render_template("view_file.html", error="Enter a valid file name."), 400
    except OSError:
        return render_template("view_file.html", error="Unable to read this file."), 422

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
