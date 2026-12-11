import re

import pytest

import db
from app import create_app


@pytest.fixture
def app(tmp_path):
    return create_app({
        "TESTING": True,
        "SECRET_KEY": "test",
        "DATABASE": str(tmp_path / "test.sqlite3"),
        "SEED_SAMPLE_DATA": True,
    })


@pytest.fixture
def client(app):
    return app.test_client()


def csrf(client):
    html = client.get("/").get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


# --- Storage -------------------------------------------------------------------

def test_seed_runs_once(app):
    with app.app_context():
        count = len(db.all_items())
        db.init_db(seed=True)
        assert len(db.all_items()) == count == len(db.SAMPLE_ITEMS)


def test_add_and_delete(app):
    with app.app_context():
        new_id = db.add_item("Test", "desc", "cat", 100)
        assert any(i["id"] == new_id for i in db.all_items())
        assert db.delete_item(new_id) is True
        assert db.delete_item(new_id) is False


def test_empty_db_without_seed(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "e.sqlite3"), "SEED_SAMPLE_DATA": False})
    resp = app.test_client().get("/")
    assert "No items yet" in resp.get_data(as_text=True)


# --- Front page ----------------------------------------------------------------

def test_front_page_lists_items(client):
    resp = client.get("/")
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "Ceramic Coffee Mug" in html
    assert "129.00" in html
    assert f"All items <span class=\"count\">({len(db.SAMPLE_ITEMS)})" in html


def test_stylesheet_served(client):
    assert client.get("/static/style.css").status_code == 200


# --- Search --------------------------------------------------------------------

def search(client, q):
    return client.get("/search", query_string={"q": q}).get_data(as_text=True)


def test_search_by_name_case_insensitive(client):
    html = search(client, "MUG")
    assert "Ceramic Coffee Mug" in html
    assert "Yoga Mat" not in html
    assert "1 result for" in html


def test_search_by_category_and_description(client):
    html = search(client, "electronics")
    assert "Bluetooth Speaker" in html and "Wireless Mouse" in html
    assert "Waterproof" in search(client, "waterproof")


def test_search_requires_all_terms(client):
    html = search(client, "running trail")
    assert "Running Shoes" in html
    assert "No items match" in search(client, "running kitchen")


def test_search_ranks_name_matches_first(client, app):
    with app.app_context():
        db.add_item("Zebra", "goes well with a lamp", "", 0)
    html = search(client, "lamp")
    assert html.index("Desk Lamp") < html.index("Zebra")


def test_search_unicode_case_insensitive(client, app):
    with app.app_context():
        db.add_item("Rødgrød med fløde", "Dansk dessert", "Mad", 4500)
    assert "Rødgrød med fløde" in search(client, "RØDGRØD")


def test_search_special_characters_are_literal(client, app):
    with app.app_context():
        db.add_item("100% cotton tee", "", "", 0)
    assert "100% cotton tee" in search(client, "100%")
    # "%" and "_" must not act as SQL wildcards: only the literal match is returned.
    assert "1 result for" in search(client, "%")
    assert "No items match" in search(client, "_")


def test_search_escapes_html(client):
    html = search(client, "<script>alert(1)</script>")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_empty_search_redirects_home(client):
    resp = client.get("/search?q=%20%20")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/")


# --- Add / delete via the site -------------------------------------------------

def test_add_item_via_form(client):
    resp = client.post("/items", data={
        "csrf_token": csrf(client), "name": "Tea Pot", "category": "Kitchen",
        "price": "199,5", "description": "Glass tea pot",
    }, follow_redirects=True)
    html = resp.get_data(as_text=True)
    assert "Added" in html and "Tea Pot" in html and "199.50" in html
    assert "Tea Pot" in search(client, "glass")


@pytest.mark.parametrize("data, message", [
    ({"name": ""}, "Name is required"),
    ({"name": "x", "price": "abc"}, "Price must be a number"),
    ({"name": "x", "price": "-1"}, "Price must be a number"),
    ({"name": "x", "price": "nan"}, "Price must be a number"),
    ({"name": "x" * 101}, "Name must be at most"),
])
def test_add_item_validation(client, data, message):
    resp = client.post("/items", data={"csrf_token": csrf(client), **data})
    assert resp.status_code == 400
    assert message in resp.get_data(as_text=True)


def test_post_without_csrf_rejected(client):
    assert client.post("/items", data={"name": "x"}).status_code == 400
    assert client.post("/items/1/delete").status_code == 400


def test_delete_item_via_form(client):
    token = csrf(client)
    resp = client.post("/items/1/delete", data={"csrf_token": token}, follow_redirects=True)
    assert "Item deleted" in resp.get_data(as_text=True)
    assert client.post("/items/1/delete", data={"csrf_token": token}).status_code == 404


def test_delete_rejects_external_redirect(client):
    token = csrf(client)
    for bad in ("https://evil.example", "//evil.example", "/\\evil.example"):
        with client.application.app_context():
            new_id = db.add_item("tmp", "", "", 0)
        resp = client.post(f"/items/{new_id}/delete", data={"csrf_token": token, "next": bad})
        assert resp.headers["Location"] == "/"
