from flask import Flask, request, render_template
import os

app = Flask(__name__)

FILES_DIR = "static"


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.form.get("filename") or request.args.get("filename") or ""

    if not filename:
        return render_template(
            "view_file.html",
            content="Please enter a filename to view."
        ), 400

    safe_filename = os.path.basename(filename)
    file_path = os.path.join(FILES_DIR, safe_filename)

    if not os.path.isfile(file_path):
        return render_template(
            "view_file.html",
            content=f"File '{safe_filename}' was not found."
        ), 404

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        content = "This file cannot be displayed as text."

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
