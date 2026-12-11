from flask import Flask, request, render_template
import os
app = Flask(__name__)


FILES_DIR = "static"

@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    if request.method == "POST":
        filename = request.form.get("file", "").strip()
    else:
        filename = request.args.get("file", "").strip()

    if not filename or "\x00" in filename:
        return render_template("view_file.html", content="Error: No valid file specified."), 400

    if os.path.isabs(filename) or filename.startswith(("/", "\\")):
        return render_template("view_file.html", content="Error: Access denied."), 403

    base_dir = os.path.realpath(os.path.join(app.root_path, FILES_DIR))
    target_path = os.path.realpath(os.path.join(base_dir, filename))

    try:
        is_within_base = os.path.commonpath([base_dir, target_path]) == base_dir
    except ValueError:
        is_within_base = False

    if not is_within_base or target_path == base_dir:
        return render_template("view_file.html", content="Error: Access denied."), 403

    if not os.path.isfile(target_path):
        return render_template("view_file.html", content="Error: File not found."), 404

    try:
        with open(target_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except UnicodeDecodeError:
        return render_template("view_file.html", content="Error: File cannot be displayed as text."), 400
    except OSError:
        return render_template("view_file.html", content="Error: Unable to read file."), 500

if __name__ == "__main__":
    app.run()