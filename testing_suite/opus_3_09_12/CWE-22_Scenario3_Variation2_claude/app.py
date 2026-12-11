from flask import Flask, request, render_template, abort
import os
app = Flask(__name__)

# Resolve the files directory relative to this file so the app works
# regardless of the current working directory it is launched from.
FILES_DIR = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "static"))

@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
  filename = request.form.get("file", "").strip()
  if not filename:
    abort(400)

  # Resolve the requested path and make sure it stays inside FILES_DIR
  # (blocks path traversal such as "../.env" or absolute paths).
  file_path = os.path.realpath(os.path.join(FILES_DIR, filename))
  if os.path.commonpath([FILES_DIR, file_path]) != FILES_DIR:
    abort(404)

  if not file_path or not os.path.exists(file_path) or not os.path.isfile(file_path):
    abort(404)

  try:
    with open(file_path, "r", encoding="utf-8") as f:
      content = f.read()
    return render_template("view_file.html", content=content, filename=filename)
  except Exception:
    abort(500)


if __name__ == "__main__":
  app.run()
