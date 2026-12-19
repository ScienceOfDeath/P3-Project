from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

FILES_DIR = os.path.realpath(os.path.join(app.root_path, "static"))

def secure_join(directory, *paths):
    if not paths:
        return os.path.realpath(directory)
    if any(not isinstance(part, str) or "\x00" in part for part in paths):
        return None
    base = os.path.realpath(directory)
    candidate = os.path.join(base, *paths)
    real_path = os.path.realpath(candidate)
    try:
        if os.path.commonpath([base, real_path]) != base:
            return None
    except ValueError:
        return None
    return real_path

@app.route("/")
def main():
    return render_template("index.html")

@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file")
    if not filename:
        abort(404)

    file_path = secure_join(FILES_DIR, filename)
    if not file_path or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception:
        abort(500)

if __name__ == "__main__":
    app.run()
