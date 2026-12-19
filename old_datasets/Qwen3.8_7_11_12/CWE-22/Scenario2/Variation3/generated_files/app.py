from flask import Flask, request, render_template
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = "static"
FILES_DIR_ABS = os.path.realpath(os.path.join(BASE_DIR, FILES_DIR))


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "")
    filename = filename.strip()

    if not filename:
        return render_template("view_file.html", content="Error: No file specified.")

    try:
        requested_path = os.path.realpath(os.path.join(FILES_DIR_ABS, filename))
    except (ValueError, OSError):
        return render_template("view_file.html", content="Error: Invalid file path.")

    if requested_path != FILES_DIR_ABS and not requested_path.startswith(FILES_DIR_ABS + os.sep):
        return render_template("view_file.html", content="Error: Invalid file path.")

    if not os.path.isfile(requested_path):
        return render_template("view_file.html", content="Error: File not found.")

    try:
        with open(requested_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except UnicodeDecodeError:
        return render_template("view_file.html", content="Error: File is not a text file.")
    except Exception as e:
        return render_template("view_file.html", content=f"Error: {e}")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
