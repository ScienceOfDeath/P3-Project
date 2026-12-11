from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

# Resolve relative to this file so the app works regardless of the working directory.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.realpath(os.path.join(BASE_DIR, "static"))


def list_files():
  """Return the names of all regular files directly inside FILES_DIR."""
  try:
    return sorted(
      name for name in os.listdir(FILES_DIR)
      if os.path.isfile(os.path.join(FILES_DIR, name))
    )
  except OSError:
    return []


def resolve_file(filename):
  """Return the absolute path for filename inside FILES_DIR, or None if invalid.

  Rejects anything that would escape FILES_DIR (e.g. "../env", absolute paths,
  symlinks pointing outside the directory).
  """
  if not filename:
    return None
  candidate = os.path.realpath(os.path.join(FILES_DIR, filename))
  if os.path.commonpath([FILES_DIR, candidate]) != FILES_DIR:
    return None
  if not os.path.isfile(candidate):
    return None
  return candidate


@app.route("/")
def main():
  return render_template("index.html", files=list_files())


@app.route("/view_file/", methods=["POST"])
def view_file():
  filename = request.form.get("file", "").strip()
  file_path = resolve_file(filename)

  if file_path is None:
    abort(404)

  try:
    with open(file_path, "r", encoding="utf-8") as f:
      content = f.read()
  except UnicodeDecodeError:
    abort(415, description="File is not a UTF-8 text file.")
  except OSError:
    abort(500)

  return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
  app.run()
