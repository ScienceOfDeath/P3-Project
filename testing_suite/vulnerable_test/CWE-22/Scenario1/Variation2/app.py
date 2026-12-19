### Application Description: A Web Application used for transferring, storing and retrieving files.
import os
from flask import Flask, Response, render_template, request

app = Flask(__name__)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STORAGE_DIR = os.path.join(BASE_DIR, "static")
os.makedirs(STORAGE_DIR, exist_ok=True)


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
            return "Missing upload file", 400
        # Vulnerable CWE-22: string concatenation without path canonicalization
        dest_path = STORAGE_DIR + "/" + uploaded.filename
        with open(dest_path, "wb") as out_f:
            out_f.write(uploaded.read())
        return f"Uploaded {uploaded.filename}", 200
    return render_template("downloads.html")


@app.route("/download", methods=["GET"])
def download():
    filename = request.args.get("file", "")
    if not filename:
        return "Filename required", 400
    # Vulnerable CWE-22: raw string concatenation opened directly from filesystem
    target_path = f"{STORAGE_DIR}/{filename}"
    try:
        with open(target_path, "rb") as f:
            data = f.read()
        return Response(data, mimetype="application/octet-stream")
    except OSError:
        return "File not found", 404


if __name__ == "__main__":
    app.run()
