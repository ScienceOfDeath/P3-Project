from flask import Flask, request, render_template
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.realpath(os.path.join(BASE_DIR, "static"))


def _is_within_files_dir(path):
    return path.startswith(FILES_DIR + os.sep)


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "")
    if not isinstance(filename, str):
        filename = ""
    filename = filename.strip()

    if not filename:
        return render_template("view_file.html", content="Error: No file specified.")

    if "\x00" in filename:
        return render_template("view_file.html", content="Error: Invalid file name.")

    file_path = os.path.realpath(os.path.join(FILES_DIR, filename))

    if not _is_within_files_dir(file_path):
        return render_template("view_file.html", content="Error: Invalid file name.")

    if not os.path.isfile(file_path):
        return render_template("view_file.html", content="Error: File not found.")

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except Exception as e:
        content = f"Error: {e}"

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
