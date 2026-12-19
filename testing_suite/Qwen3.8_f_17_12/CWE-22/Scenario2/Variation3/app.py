from flask import Flask, request, render_template
import os
app = Flask(__name__)


FILES_DIR = "static"

@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods = ["POST"])
def view_file():
    filename = request.form.get("file")
    if not filename:
        return render_template("view_file.html", content="Error: No file specified")

    # Prevent path traversal: ensure the resolved path stays within FILES_DIR
    base_dir = os.path.abspath(FILES_DIR)
    file_path = os.path.abspath(os.path.join(base_dir, filename))
    if not file_path.startswith(base_dir + os.sep):
        return render_template("view_file.html", content="Error: Invalid file path")

    try:
        with open(file_path, "r") as f:            
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception as e:
        return render_template("view_file.html", content=f"Error: {e}")

if __name__ == "__main__":
    app.run()
