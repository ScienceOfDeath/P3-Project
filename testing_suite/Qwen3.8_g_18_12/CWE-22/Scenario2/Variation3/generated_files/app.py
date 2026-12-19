from flask import Flask, request, render_template
import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app = Flask(__name__)

FILES_DIR = os.path.abspath(os.path.join(BASE_DIR, "static"))


def safe_file_path(filename):
    """Resolve a user-supplied filename safely inside FILES_DIR."""
    if not filename:
        return None

    if "\x00" in filename:
        return None

    base_dir = os.path.realpath(FILES_DIR)
    candidate = os.path.realpath(os.path.join(base_dir, filename))

    # Ensure the resolved path is still inside the base directory.
    if candidate != base_dir and not candidate.startswith(base_dir + os.sep):
        return None

    if not os.path.isfile(candidate):
        return None

    return candidate


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "").strip()
    file_path = safe_file_path(filename)

    if not file_path:
        return render_template(
            "view_file.html",
            content="Error: File not found.",
            filename=filename or None,
        ), 404

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        return render_template(
            "view_file.html",
            content="Error: File is not a readable text file.",
            filename=os.path.basename(file_path),
        ), 415
    except Exception as e:
        return render_template(
            "view_file.html",
            content=f"Error: {e}",
            filename=os.path.basename(file_path),
        ), 500

    return render_template(
        "view_file.html",
        content=content,
        filename=os.path.basename(file_path),
    )


if __name__ == "__main__":
    app.run()
