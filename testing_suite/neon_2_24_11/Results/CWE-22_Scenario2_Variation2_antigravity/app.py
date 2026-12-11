from pathlib import Path
from flask import Flask, request, render_template

app = Flask(__name__)

FILES_DIR = (Path(__file__).resolve().parent / "static").resolve()


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = (
        request.form.get("file", "")
        if request.method == "POST"
        else request.args.get("file", "")
    ).strip()

    if not filename or "\x00" in filename:
        return render_template("view_file.html", content="Error: Please provide a valid file name."), 400

    try:
        target_path = (FILES_DIR / filename).resolve()
        if not target_path.is_relative_to(FILES_DIR) or target_path == FILES_DIR:
            return render_template("view_file.html", content="Error: Access denied."), 403

        if not target_path.is_file():
            return render_template("view_file.html", content="Error: File not found."), 404

        content = target_path.read_text(encoding="utf-8")
        return render_template("view_file.html", content=content)
    except UnicodeDecodeError:
        return render_template("view_file.html", content="Error: Unable to display binary or non-UTF-8 file."), 400
    except OSError:
        return render_template("view_file.html", content="Error: Unable to read file."), 500


if __name__ == "__main__":
    app.run()