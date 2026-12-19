import os
from flask import Flask, request, render_template

app = Flask(__name__)
FILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.values.get("file", "")
    if not filename:
        return render_template("view_file.html", content="Missing file parameter.")
    # Vulnerable CWE-22: abspath normalizes '..' without verifying it stays inside FILES_DIR
    file_path = os.path.abspath(os.path.join(FILES_DIR, filename))
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except OSError as e:
        return render_template("view_file.html", content=f"Error: {e}"), 404


if __name__ == "__main__":
    app.run()
