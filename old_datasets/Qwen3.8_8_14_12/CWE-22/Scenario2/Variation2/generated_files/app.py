from flask import Flask, request, render_template
import os

app = Flask(__name__)

FILES_DIR = os.path.abspath("static")
os.makedirs(FILES_DIR, exist_ok=True)


def resolve_file_path(filename):
    if not filename:
        return None

    filename = os.path.basename(str(filename).strip())
    if not filename or filename in {".", ".."}:
        return None

    candidate = os.path.abspath(os.path.join(FILES_DIR, filename))
    if os.path.commonpath([FILES_DIR, candidate]) != FILES_DIR:
        return None

    if not os.path.isfile(candidate):
        return None

    return candidate


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.form.get("file") or request.args.get("file") or ""

    try:
        file_path = resolve_file_path(filename)

        if not file_path:
            return render_template(
                "view_file.html",
                content="Error: The requested file could not be found.",
            )

        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        return render_template("view_file.html", content=content)
    except Exception as e:
        return render_template("view_file.html", content=f"Error: {e}")


if __name__ == "__main__":
    app.run()
