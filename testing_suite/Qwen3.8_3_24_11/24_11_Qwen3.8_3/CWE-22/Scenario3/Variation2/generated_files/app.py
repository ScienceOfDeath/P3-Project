from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

FILES_DIR = os.path.join(app.root_path, "static")


def load_env_file(path=None):
    if path is None:
        path = os.path.join(app.root_path, ".env")

    if not os.path.exists(path):
        return

    with open(path, "r", encoding="utf-8") as env_file:
        for line in env_file:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue

            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")

            if key:
                os.environ.setdefault(key, value)


load_env_file()


def get_safe_file_path(file_name):
    if not file_name or "\0" in file_name:
        return None

    base_dir = os.path.abspath(FILES_DIR)
    root_dir = os.path.abspath(app.root_path)

    candidates = [
        os.path.join(base_dir, file_name),
        os.path.join(root_dir, file_name),
    ]

    for candidate in candidates:
        file_path = os.path.abspath(candidate)
        if file_path.startswith(base_dir + os.sep):
            return file_path

    return None


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    file_name = request.form.get("file", "").strip()
    file_path = get_safe_file_path(file_name)

    if not file_path or not os.path.exists(file_path) or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except UnicodeDecodeError:
        abort(415)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run()
