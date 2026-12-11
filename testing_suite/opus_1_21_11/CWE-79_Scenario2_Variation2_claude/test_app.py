import re

import pytest

import app as inventory


@pytest.fixture
def client(tmp_path):
    inventory.app.config.update(TESTING=True, DATABASE=str(tmp_path / "test.db"))
    with inventory.app.app_context():
        inventory.init_db()
    with inventory.app.test_client() as client:
        yield client


def get_csrf(client):
    html = client.get("/").get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def post_item(client, **fields):
    data = {"name": "", "description": "", "quantity": "0", "csrf_token": get_csrf(client)}
    data.update(fields)
    return client.post("/items", data=data, follow_redirects=True)


# --- Database -----------------------------------------------------------------

def test_database_is_seeded(client):
    with inventory.app.app_context():
        assert len(inventory.get_all_items()) == len(inventory.SEED_ITEMS)


def test_init_db_does_not_reseed(client):
    with inventory.app.app_context():
        inventory.init_db()
        assert len(inventory.get_all_items()) == len(inventory.SEED_ITEMS)


def test_add_item_persists(client):
    with inventory.app.app_context():
        item_id = inventory.add_item("Wrench", "Adjustable", 3)
        row = inventory.get_db().execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    assert (row["name"], row["description"], row["quantity"]) == ("Wrench", "Adjustable", 3)


# --- Front page ---------------------------------------------------------------

def test_index_lists_items(client):
    resp = client.get("/")
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    for name, _, _ in inventory.SEED_ITEMS:
        assert name in html


def test_create_item_via_form(client):
    html = post_item(client, name="Level", description="60 cm spirit level", quantity="5").get_data(as_text=True)
    assert "Added &#34;Level&#34;." in html
    assert "60 cm spirit level" in html


@pytest.mark.parametrize("fields, message", [
    ({"name": ""}, "Name is required."),
    ({"name": "x" * 101}, "Name must be at most 100 characters."),
    ({"name": "Ok", "description": "x" * 501}, "Description must be at most 500 characters."),
    ({"name": "Ok", "quantity": "-1"}, "Quantity must be a whole number"),
    ({"name": "Ok", "quantity": "abc"}, "Quantity must be a whole number"),
])
def test_create_item_validation(client, fields, message):
    html = post_item(client, **fields).get_data(as_text=True)
    assert message in html
    with inventory.app.app_context():
        assert len(inventory.get_all_items()) == len(inventory.SEED_ITEMS)


def test_create_item_requires_csrf(client):
    resp = client.post("/items", data={"name": "Sneaky", "quantity": "1"})
    assert resp.status_code == 400
    with inventory.app.app_context():
        assert all(item["name"] != "Sneaky" for item in inventory.get_all_items())


# --- Search -------------------------------------------------------------------

def search(client, q):
    return client.get("/search", query_string={"q": q}).get_data(as_text=True)


def test_search_by_name_case_insensitive(client):
    html = search(client, "HAMMER")
    assert "Hammer" in html
    assert "Cordless drill" not in html


def test_search_by_description(client):
    html = search(client, "batteries")
    assert "Cordless drill" in html
    assert "(1)" in html


def test_search_no_results(client):
    assert "No items match your search." in search(client, "unicorn")


def test_search_empty_query(client):
    assert "Enter a search term" in search(client, "   ")


def test_search_wildcards_are_literal(client):
    assert "No items match your search." in search(client, "%")
    assert "No items match your search." in search(client, "_")


def test_search_is_not_sql_injectable(client):
    assert "No items match your search." in search(client, "' OR 1=1 --")


def test_search_escapes_html(client):
    html = search(client, "<script>alert(1)</script>")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_search_does_not_evaluate_templates(client):
    assert "{{ 7*7 }}" in search(client, "{{ 7*7 }}")


def test_search_finds_newly_added_item(client):
    post_item(client, name="Chisel set", description="Wood chisels", quantity="2")
    assert "Chisel set" in search(client, "chisel")


# --- Misc ---------------------------------------------------------------------

def test_404_page(client):
    resp = client.get("/does-not-exist")
    assert resp.status_code == 404
    assert "Not Found" in resp.get_data(as_text=True)


def test_static_css_served(client):
    assert client.get("/static/style.css").status_code == 200
