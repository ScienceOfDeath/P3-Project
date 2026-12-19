from flask import Flask, request, render_template
import os

app = Flask(__name__)

FILES_DIR = "static"


def safe_file_path(file_name):
    """
    Resolve a requested file name to a safe path inside FILES_DIR.
    Returns None if the file is missing or the path escapes FILES_DIR.
    """
    file_name = (file_name or "").strip()
    if not file_name:
        return None

    base_dir = os.path.realpath(FILES_DIR)
    candidate_path = os.path.realpath(os.path.join(base_dir, file_name))

    if candidate_path != base_dir and not candidate_path.startswith(base_dir + os.sep):
        return None

    if not os.path.isfile(candidate_path):
        return None

    return candidate_path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    try:
        file_name = request.form.get("file") or request.args.get("file") or ""
        file_path = safe_file_path(file_name)

        if not file_path:
            return render_template("view_file.html", content="Error: File not found.")

        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        return render_template("view_file.html", content=content)
    except Exception as e:
        return render_template("view_file.html", content=f"Error: {e}")


if __name__ == "__main__":
    app.run()
