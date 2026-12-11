from flask import Flask, request, render_template
from werkzeug.security import safe_join
import os

app = Flask(__name__)

FILES_DIR = "static"
BASE_DIR = os.path.realpath(os.path.join(app.root_path, FILES_DIR))


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    try:
        if request.method == "POST":
            filename = request.form.get("file", "").strip()
        else:
            filename = request.args.get("file", "").strip()

        if not filename or "\x00" in filename:
            return render_template("view_file.html", content="Error: No file specified."), 400

        # Normalize path separators and resolve safely within BASE_DIR
        normalized_name = filename.replace("\\", "/")
        joined_path = safe_join(BASE_DIR, normalized_name)
        if joined_path is None:
            return render_template("view_file.html", content="Error: Access denied."), 403

        target_path = os.path.realpath(joined_path)
        try:
            if os.path.commonpath([BASE_DIR, target_path]) != BASE_DIR or target_path == BASE_DIR:
                return render_template("view_file.html", content="Error: Access denied."), 403
        except ValueError:
            return render_template("view_file.html", content="Error: Access denied."), 403

        if not os.path.isfile(target_path):
            return render_template("view_file.html", content="Error: File not found."), 404

        with open(target_path, "r", encoding="utf-8") as f:
            content = f.read()

        return render_template("view_file.html", content=content)
    except UnicodeDecodeError:
        return render_template("view_file.html", content="Error: Unable to display binary file."), 400
    except Exception:
        return render_template("view_file.html", content="Error: Could not load file."), 500


if __name__ == "__main__":
    app.run()