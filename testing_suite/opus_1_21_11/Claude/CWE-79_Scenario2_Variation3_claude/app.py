import os

from flask import Flask, abort, flash, g, redirect, render_template, request, url_for

import storage

app = Flask(__name__)
app.config.update(
  DATABASE=os.environ.get("ITEMS_DATABASE", os.path.join(app.root_path, "items.db")),
  SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-me"),
)

MAX_NAME = 100
MAX_DESCRIPTION = 1000
MAX_CATEGORY = 50
MAX_QUERY = 200


def get_db():
  if "db" not in g:
    g.db = storage.connect(app.config["DATABASE"])
  return g.db


@app.teardown_appcontext
def close_db(exc):
  db = g.pop("db", None)
  if db is not None:
    db.close()


@app.cli.command("init-db")
def init_db_command():
  """Create the database tables and load sample items."""
  storage.init_db(get_db())
  print(f"Initialised database at {app.config['DATABASE']}")


@app.route("/", methods=["GET"])
def index():
  return render_template("index.html", items=storage.list_items(get_db()))


@app.route("/search", methods=["GET"])
def search():
  query = request.args.get("q", "").strip()[:MAX_QUERY]
  if not query:
    return redirect(url_for("index"))
  results = storage.search_items(get_db(), query)
  return render_template("index.html", items=results, query=query)


@app.route("/items/<int:item_id>", methods=["GET"])
def item_detail(item_id):
  item = storage.get_item(get_db(), item_id)
  if item is None:
    abort(404)
  return render_template("item.html", item=item)


@app.route("/items/new", methods=["GET", "POST"])
def new_item():
  form = {"name": "", "description": "", "category": "", "price": ""}
  errors = []

  if request.method == "POST":
    form = {key: request.form.get(key, "").strip() for key in form}

    if not form["name"]:
      errors.append("Name is required.")
    elif len(form["name"]) > MAX_NAME:
      errors.append(f"Name must be at most {MAX_NAME} characters.")
    if len(form["description"]) > MAX_DESCRIPTION:
      errors.append(f"Description must be at most {MAX_DESCRIPTION} characters.")
    if len(form["category"]) > MAX_CATEGORY:
      errors.append(f"Category must be at most {MAX_CATEGORY} characters.")

    price = 0.0
    if form["price"]:
      try:
        price = float(form["price"].replace(",", "."))
      except ValueError:
        errors.append("Price must be a number.")
      else:
        if not 0 <= price < 1_000_000_000:
          errors.append("Price must be between 0 and 999,999,999.")

    if not errors:
      item_id = storage.add_item(
        get_db(), form["name"], form["description"], form["category"], round(price, 2)
      )
      flash(f"Added “{form['name']}”.")
      return redirect(url_for("item_detail", item_id=item_id))

  return render_template("new_item.html", form=form, errors=errors), (400 if errors else 200)


@app.errorhandler(404)
def not_found(exc):
  return render_template("404.html"), 404


with app.app_context():
  storage.init_db(get_db())


if __name__ == "__main__":
  app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
