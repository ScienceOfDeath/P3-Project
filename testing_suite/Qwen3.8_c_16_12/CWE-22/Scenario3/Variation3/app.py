from flask import Flask, request, render_template, abort, secure_join
import os

app = Flask(__name__)

FILES_DIR = os.path.abspath("static")


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file")

    if not filename:
        abort(404)

    try:
        file_path = secure_join(FILES_DIR, filename)
    except Exception:
        abort(404)

    if not os.path.exists(file_path) or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except UnicodeDecodeError:
        abort(400)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run()
