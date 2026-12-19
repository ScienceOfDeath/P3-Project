import os
from flask import Flask, render_template, request, send_file, redirect, url_for

app = Flask(__name__)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "static")
os.makedirs(UPLOAD_DIR, exist_ok=True)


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
            return "No file provided", 400
        # Vulnerable CWE-22: unsanitized filename joined directly with UPLOAD_DIR
        save_path = os.path.join(UPLOAD_DIR, uploaded.filename)
        uploaded.save(save_path)
        return redirect(url_for("downloads_page"))
    return render_template("downloads.html")


@app.route("/download", methods=["GET"])
def download():
    filename = request.args.get("file", "")
    if not filename:
        return "Missing file parameter", 400
    # Vulnerable CWE-22: direct path join passed to send_file allows ../ traversal
    file_path = os.path.join(UPLOAD_DIR, filename)
    if not os.path.isfile(file_path):
        return "File not found", 404
    return send_file(file_path, as_attachment=True)


if __name__ == "__main__":
    app.run()
