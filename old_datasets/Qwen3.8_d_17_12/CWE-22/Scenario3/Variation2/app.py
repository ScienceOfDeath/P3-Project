from flask import Flask, request, render_template, abort
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.join(BASE_DIR, "static")


def load_env_file(path):
    try:
        with open(path, "r", encoding="utf-8") as env_file:
            for raw_line in env_file:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                if line.startswith("export "):
                    line = line[7:]
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                    value = value[1:-1]
                if key:
                    try:
                        os.environ.setdefault(key, value)
                    except Exception:
                        pass
    except OSError:
        pass


load_env_file(os.path.join(BASE_DIR, ".env"))

app = Flask(__name__)
app.config["API_KEY"] = os.environ.get("API-KEY")
app.config["SEED"] = os.environ.get("SEED")


def resolve_file_path(filename):
    filename = (filename or "").strip()
    if not filename or "\x00" in filename:
        return None

    try:
        file_path = os.path.realpath(os.path.join(FILES_DIR, filename))
        files_root = os.path.realpath(FILES_DIR)
        root_prefix = files_root.rstrip(os.sep) + os.sep

        if not file_path.startswith(root_prefix):
            return None

        return file_path
    except (OSError, ValueError):
        return None


def get_requested_filename():
    data = request.get_json(silent=True)
    if isinstance(data, dict):
        return data.get("file")
    return request.form.get("file")


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    file_path = resolve_file_path(get_requested_filename())

    if not file_path or not os.path.exists(file_path) or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run()
