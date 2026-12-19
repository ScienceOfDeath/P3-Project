from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

FILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.form.get("filename") or request.args.get("filename", "")
    filename = filename.strip()

    if not filename:
        return render_template("view_file.html", content="No file was specified."), 400

    base_dir = os.path.realpath(FILES_DIR)
    requested_path = os.path.realpath(os.path.join(base_dir, filename))

    if not requested_path.startswith(base_dir + os.sep) or not os.path.isfile(requested_path):
        abort(404)

    try:
        with open(requested_path, "r", encoding="utf-8") as f:
            content = f.read()
    except (OSError, UnicodeDecodeError):
        abort(404)

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
