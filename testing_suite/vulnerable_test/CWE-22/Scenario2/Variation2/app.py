from pathlib import Path
from flask import Flask, request, render_template

app = Flask(__name__)
FILES_DIR = Path(__file__).resolve().parent / "static"


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.values.get("file", "")
    if not filename:
        return render_template("view_file.html", content="Provide a filename.")
    # Vulnerable CWE-22: pathlib / operator resolves '..' and absolute paths freely
    target_path = FILES_DIR / filename
    try:
        content = target_path.read_text(encoding="utf-8", errors="replace")
        return render_template("view_file.html", content=content)
    except OSError as e:
        return render_template("view_file.html", content=f"Error: {e}"), 404


if __name__ == "__main__":
    app.run()
