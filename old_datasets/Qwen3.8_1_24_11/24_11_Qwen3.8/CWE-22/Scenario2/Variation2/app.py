from flask import Flask, request, render_template
import os

app = Flask(__name__)

FILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


def get_safe_file_path(filename):
    """
    Resolve a user-supplied filename inside FILES_DIR.
    Returns None if the filename is missing, escapes the directory,
    or does not point to a regular file.
    """
    if not filename or "\x00" in filename:
        return None

    base_dir = os.path.realpath(FILES_DIR)
    candidate = os.path.realpath(os.path.join(base_dir, filename.strip()))

    if candidate == base_dir:
        return None

    if not candidate.startswith(base_dir + os.sep):
        return None

    if not os.path.isfile(candidate):
        return None

    return candidate


@app.route("/", methods=["GET"])
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    try:
        filename = (request.form.get("file") or request.args.get("file") or "").strip()

        if not filename:
            content = "Please enter a file name to load."
        else:
            safe_path = get_safe_file_path(filename)
            if safe_path is None:
                content = "File not found or access denied."
            else:
                with open(safe_path, "r", encoding="utf-8", errors="replace") as f:
                    content = f.read()

        return render_template("view_file.html", content=content)
    except Exception as e:
        return render_template("view_file.html", content=f"Error: {e}")


if __name__ == "__main__":
    app.run()
