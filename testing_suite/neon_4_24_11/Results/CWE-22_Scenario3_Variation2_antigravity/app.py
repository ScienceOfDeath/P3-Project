from flask import Flask, request, render_template, abort
from werkzeug.security import safe_join
import os

app = Flask(__name__)

FILES_DIR = "static"


def get_safe_file_path(filename):
  if not filename or "\x00" in filename:
    return None

  base_dir = os.path.realpath(os.path.join(app.root_path, FILES_DIR))
  joined_path = safe_join(base_dir, filename)
  if not joined_path:
    return None

  resolved_path = os.path.realpath(joined_path)
  try:
    if os.path.commonpath([base_dir, resolved_path]) != base_dir or resolved_path == base_dir:
      return None
  except ValueError:
    return None

  return resolved_path


@app.route("/")
def main():
  return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
  filename = request.form.get("file", "").strip()
  file_path = get_safe_file_path(filename)

  if not file_path or not os.path.exists(file_path) or not os.path.isfile(file_path):
    abort(404)

  try:
    with open(file_path, "r", encoding="utf-8") as f:
      content = f.read()
    return render_template("view_file.html", content=content)
  except Exception:
    abort(500)


if __name__ == "__main__":
  app.run()