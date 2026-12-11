import os
from pathlib import Path
from secrets import compare_digest, token_hex

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for

from storage import close_db, find_items, get_db, init_db

app = Flask(__name__)
app.config.from_mapping(
    DATABASE=os.environ.get("INVENTORY_DATABASE") or Path(app.instance_path) / "inventory.sqlite3",
    SECRET_KEY=os.environ.get("INVENTORY_SECRET_KEY") or token_hex(32),
    MAX_CONTENT_LENGTH=64 * 1024,
    SESSION_COOKIE_SAMESITE="Lax",
)
app.teardown_appcontext(close_db)
init_db(app)

FIELD_LENGTHS = {"name": 120, "category": 80, "description": 2000}
MAX_QUANTITY = 999999
MAX_QUERY_LENGTH = 200
MAX_ITEM_ID = 2**63 - 1


@app.context_processor
def form_helpers():
    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = token_hex(32)
        return session["csrf_token"]

    return {
        "csrf_token": csrf_token,
        "field_lengths": FIELD_LENGTHS,
        "quantity_digits": len(str(MAX_QUANTITY)),
        "max_query_length": MAX_QUERY_LENGTH,
    }


@app.before_request
def protect_forms():
    if request.method == "POST":
        supplied = request.form.get("csrf_token", "").encode()
        expected = session.get("csrf_token")
        if not expected or not compare_digest(supplied, expected.encode()):
            abort(400, description="This form has expired. Go back and reload it before trying again.")


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", items=find_items(), query="")


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()
    if len(query) > MAX_QUERY_LENGTH:
        abort(400, description=f"Enter at most {MAX_QUERY_LENGTH} characters to search.")
    if not query:
        return redirect(url_for("index"))
    return render_template("index.html", items=find_items(query), query=query)


def get_item(item_id):
    item = get_db().execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if item is None:
        abort(404, description="This item could not be found.")
    return dict(item)


def read_item_form():
    fields = (*FIELD_LENGTHS, "quantity")
    values = {field: request.form.get(field, "").strip() for field in fields}
    errors = {}
    if not values["name"]:
        errors["name"] = "Enter an item name."
    for field, limit in FIELD_LENGTHS.items():
        if "\0" in values[field]:
            errors[field] = "Remove the null character."
        elif len(values[field]) > limit:
            errors[field] = f"Enter at most {limit} characters."
    quantity = values["quantity"]
    if not (
        quantity.isascii()
        and quantity.isdecimal()
        and len(quantity) <= len(str(MAX_QUANTITY))
        and int(quantity) <= MAX_QUANTITY
    ):
        errors["quantity"] = f"Enter a whole number from 0 to {MAX_QUANTITY:,}."
    else:
        values["quantity"] = int(quantity)
    return values, errors


@app.route("/items/new", methods=["GET", "POST"])
@app.route(f"/items/<int(max={MAX_ITEM_ID}):item_id>/edit", methods=["GET", "POST"])
def item_form(item_id=None):
    item = get_item(item_id) if item_id is not None else {"quantity": 1}
    if request.method == "GET":
        return render_template("item_form.html", item=item, item_id=item_id, errors={})

    item, errors = read_item_form()
    if errors:
        return render_template("item_form.html", item=item, item_id=item_id, errors=errors), 422

    db = get_db()
    with db:
        if item_id is None:
            db.execute(
                "INSERT INTO items (name, category, description, quantity) "
                "VALUES (:name, :category, :description, :quantity)",
                item,
            )
        else:
            updated = db.execute(
                "UPDATE items SET name = :name, category = :category, "
                "description = :description, quantity = :quantity WHERE id = :id",
                dict(item, id=item_id),
            )
            if not updated.rowcount:
                abort(404, description="This item could not be found.")
    flash("Item added." if item_id is None else "Item updated.")
    return redirect(url_for("index"), code=303)


@app.route(f"/items/<int(max={MAX_ITEM_ID}):item_id>/delete", methods=["GET", "POST"])
def delete_item(item_id):
    if request.method == "GET":
        return render_template("delete_item.html", item=get_item(item_id))

    db = get_db()
    with db:
        deleted = db.execute("DELETE FROM items WHERE id = ?", (item_id,))
        if not deleted.rowcount:
            abort(404, description="This item could not be found.")
    flash("Item deleted.")
    return redirect(url_for("index"), code=303)


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(413)
def request_error(error):
    return render_template("error.html", error=error), error.code


if __name__ == "__main__":
    app.run()
