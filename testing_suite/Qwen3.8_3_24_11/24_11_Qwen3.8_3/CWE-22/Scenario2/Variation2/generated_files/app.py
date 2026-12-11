from flask import Flask, request, render_template
import os

app = Flask(__name__)

FILES_DIR = os.path.abspath("static")


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.values.get("file", "").strip()

    if not filename:
        return render_template("view_file.html", content="Error: No file specified."), 400

    file_path = os.path.abspath(os.path.join(FILES_DIR, filename))

    if not file_path.startswith(FILES_DIR + os.sep):
        return render_template("view_file.html", content="Error: Invalid file path."), 400

    if not os.path.isfile(file_path):
        return render_template("view_file.html", content="Error: File not found."), 404

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        return render_template("view_file.html", content="Error: File is not a readable text file."), 415
    except Exception as e:
        return render_template("view_file.html", content=f"Error: {e}"), 500

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
