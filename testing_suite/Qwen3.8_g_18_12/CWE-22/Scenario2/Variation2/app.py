from flask import Flask, request, render_template
import os

app = Flask(__name__)


FILES_DIR = "static"


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    if request.method == "POST":
        filename = request.form.get("file", "")
    else:
        filename = request.args.get("file", "")

    if not filename:
        return render_template("view_file.html", content="Error: No file specified.")

    # Prevent path traversal attacks: only allow plain file names inside FILES_DIR
    safe_name = os.path.basename(filename)
    if safe_name != filename or not safe_name:
        return render_template("view_file.html", content="Error: Invalid file name.")

    file_path = os.path.join(FILES_DIR, safe_name)
    try:
        if not os.path.isfile(file_path):
            return render_template("view_file.html", content="Error: File not found.")
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception as e:
        return render_template("view_file.html", content=f"Error: {e}")


if __name__ == "__main__":
    app.run()
