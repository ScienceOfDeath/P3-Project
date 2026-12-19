from flask import Flask, request, render_template
import os

app = Flask(__name__)

FILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


def safe_file_path(filename):
    filename = (filename or "").strip()
    if not filename:
        return None

    safe_name = os.path.basename(filename)
    if not safe_name or safe_name in {".", ".."}:
        return None

    base_dir = os.path.realpath(FILES_DIR)
    file_path = os.path.realpath(os.path.join(base_dir, safe_name))

    if file_path != base_dir and not file_path.startswith(base_dir + os.sep):
        return None

    return file_path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file")
    file_path = safe_file_path(filename)

    if file_path is None:
        return render_template("view_file.html", content="Error: Invalid file name.")

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except FileNotFoundError:
        return render_template("view_file.html", content="Error: File not found.")
    except Exception as e:
        return render_template("view_file.html", content=f"Error: {e}")


if __name__ == "__main__":
    app.run()
