from flask import Flask, request, render_template
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.join(BASE_DIR, "static")


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.form.get("filename") or request.args.get("filename") or ""
    filename = os.path.basename(filename.strip())

    if not filename:
        return render_template("view_file.html", content="Please enter a filename to view.")

    files_dir_real = os.path.realpath(FILES_DIR)
    file_path = os.path.realpath(os.path.join(files_dir_real, filename))

    try:
        if os.path.commonpath([files_dir_real, file_path]) != files_dir_real:
            return render_template("view_file.html", content="Invalid filename.")
    except ValueError:
        return render_template("view_file.html", content="Invalid filename.")

    if not os.path.isfile(file_path):
        return render_template("view_file.html", content=f"File '{filename}' not found.")

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except OSError:
        return render_template("view_file.html", content="Could not read the requested file.")

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
