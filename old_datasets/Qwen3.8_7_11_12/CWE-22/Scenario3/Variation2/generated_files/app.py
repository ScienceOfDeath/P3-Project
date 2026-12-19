from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

FILES_DIR = "static"

@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "").strip()

    if not filename or "\0" in filename:
        abort(400)

    files_base = os.path.realpath(FILES_DIR)
    file_path = os.path.realpath(os.path.join(FILES_DIR, filename))

    # Prevent path traversal outside the allowed files directory
    if os.path.commonpath([files_base, file_path]) != files_base:
        abort(404)

    if not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run()
