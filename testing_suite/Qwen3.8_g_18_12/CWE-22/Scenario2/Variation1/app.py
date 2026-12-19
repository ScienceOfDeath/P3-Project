from flask import Flask, request, render_template
import os

app = Flask(__name__)

FILES_DIR = os.path.abspath("static")


def safe_file_path(filename):
    filename = (filename or "").strip()
    if not filename:
        return None

    candidate = os.path.realpath(os.path.join(FILES_DIR, filename))
    base = os.path.realpath(FILES_DIR)

    if candidate != base and not candidate.startswith(base + os.sep):
        return None

    return candidate


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.values.get("filename") or request.values.get("file") or "file.txt"
    file_path = safe_file_path(filename)

    if file_path is None:
        content = "Invalid file path."
    elif not os.path.isfile(file_path):
        content = f"File '{os.path.basename(file_path)}' not found."
    else:
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                content = f.read()
        except UnicodeDecodeError:
            content = "This file is not a text file and cannot be displayed."
        except OSError:
            content = "Unable to read the requested file."

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
