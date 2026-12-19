from flask import Flask, request, render_template
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.join(BASE_DIR, "static")


def resolve_safe_file(filename):
    if not filename:
        return None

    filename = filename.strip()
    if not filename or "\x00" in filename:
        return None

    filename = os.path.basename(filename)
    if not filename or filename in {".", ".."}:
        return None

    files_dir = os.path.abspath(FILES_DIR)
    file_path = os.path.abspath(os.path.join(files_dir, filename))

    try:
        common = os.path.commonpath([files_dir, file_path])
    except ValueError:
        return None

    if common != files_dir:
        return None

    if not os.path.isfile(file_path):
        return None

    return file_path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "")
    file_path = resolve_safe_file(filename)

    if file_path is None:
        return render_template("view_file.html", content="Error: File not found."), 404

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        return render_template("view_file.html", content="Error: File is not a valid text file."), 400
    except Exception as e:
        return render_template("view_file.html", content=f"Error: {e}"), 500

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
