from flask import Flask, request, render_template
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.join(BASE_DIR, "static")


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "")

    if not filename:
        return render_template("view_file.html", content="Error: No file specified.")

    base_dir = os.path.realpath(FILES_DIR)
    file_path = os.path.realpath(os.path.join(base_dir, filename))

    if file_path != base_dir and not file_path.startswith(base_dir + os.sep):
        return render_template("view_file.html", content="Error: Invalid file path.")

    if not os.path.isfile(file_path):
        return render_template("view_file.html", content="Error: File not found.")

    try:
        with open(file_path, "r") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception as e:
        return render_template("view_file.html", content=f"Error: {e}")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
