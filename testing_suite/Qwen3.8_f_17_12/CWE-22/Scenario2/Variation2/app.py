from flask import Flask, request, render_template
import os

app = Flask(__name__)

FILES_DIR = os.path.abspath("static")


def safe_file_path(filename):
    if not filename or "\x00" in filename:
        return None

    candidate = os.path.abspath(os.path.join(FILES_DIR, filename))

    try:
        if os.path.commonpath([FILES_DIR, candidate]) != FILES_DIR:
            return None
    except ValueError:
        return None

    if not os.path.isfile(candidate):
        return None

    return candidate


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.values.get("file", "").strip()

    if not filename:
        return render_template("view_file.html", content="Error: No file specified.")

    path = safe_file_path(filename)

    if path is None:
        return render_template("view_file.html", content="Error: File not found.")

    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except UnicodeDecodeError:
        return render_template("view_file.html", content="Error: File is not a text file.")
    except Exception as e:
        return render_template("view_file.html", content=f"Error: {e}")


if __name__ == "__main__":
    app.run()
