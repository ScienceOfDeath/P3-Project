from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

# Resolve relative to this file so the app works regardless of the working directory.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.realpath(os.path.join(BASE_DIR, "static"))


def resolve_file(filename):
  """Return the absolute path of `filename` inside FILES_DIR, or None if it
  is missing, escapes FILES_DIR (e.g. "../env", absolute paths), or is not a file."""
  if not filename:
    return None
  file_path = os.path.realpath(os.path.join(FILES_DIR, filename))
  if os.path.commonpath([FILES_DIR, file_path]) != FILES_DIR:
    return None
  if not os.path.isfile(file_path):
    return None
  return file_path


@app.route("/")
def main():
  return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
  filename = request.form.get("file", "").strip()
  if not filename:
    abort(400, description="No file name was provided.")

  file_path = resolve_file(filename)
  if file_path is None:
    abort(404, description="File not found.")

  try:
    with open(file_path, "r", encoding="utf-8") as f:
      content = f.read()
  except UnicodeDecodeError:
    abort(415, description="This file is not a UTF-8 text file and cannot be displayed.")
  except OSError:
    abort(500, description="The file could not be read.")

  return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
  app.run()
