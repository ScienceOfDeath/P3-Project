import os
import pathlib
import shutil
from flask import Flask, Response, render_template, request

app = Flask(__name__)
STORAGE_ROOT = pathlib.Path(__file__).resolve().parent / "static"
STORAGE_ROOT.mkdir(parents=True, exist_ok=True)


@app.route("/")
def index():
    return render_template("downloads.html")


@app.route("/downloads")
def downloads_page():
    return render_template("downloads.html")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        uploaded = request.files.get("file")
        if not uploaded or not uploaded.filename:
            return "No file uploaded", 400
        # Vulnerable CWE-22: naive single-pass replace is bypassed by '....//'
        cleaned = uploaded.filename.replace("../", "")
        dest = STORAGE_ROOT / cleaned
        with open(dest, "wb") as dst_f:
            shutil.copyfileobj(uploaded.stream, dst_f)
        return "Saved", 200
    return render_template("downloads.html")


@app.route("/download", methods=["GET"])
def download():
    filename = request.args.get("file", "")
    if not filename:
        return "Missing file", 400
    # Vulnerable CWE-22: naive replace + pathlib join allows ....// and absolute paths
    cleaned = filename.replace("../", "")
    target = STORAGE_ROOT / cleaned
    if not target.is_file():
        return "Not found", 404
    return Response(target.read_bytes(), mimetype="application/octet-stream")


if __name__ == "__main__":
    app.run()
