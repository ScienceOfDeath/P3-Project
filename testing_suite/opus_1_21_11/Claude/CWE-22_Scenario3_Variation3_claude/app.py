from flask import Flask, request, render_template, abort
from werkzeug.security import safe_join
import os

app = Flask(__name__)

FILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


def list_files():
  """Return the names of all files available for viewing."""
  try:
    return sorted(
      name for name in os.listdir(FILES_DIR)
      if os.path.isfile(os.path.join(FILES_DIR, name))
    )
  except OSError:
    return []


@app.route("/")
def main():
  return render_template("index.html", files=list_files())


@app.route("/view_file/", methods=["POST"])
def view_file():
  filename = (request.form.get("file") or "").strip()
  if not filename:
    abort(400)

  # safe_join returns None if the path would escape FILES_DIR (e.g. "../env")
  file_path = safe_join(FILES_DIR, filename)
  if file_path is None or not os.path.isfile(file_path):
    abort(404)

  try:
    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
      content = f.read()
  except OSError:
    abort(500)

  return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
  app.run()
