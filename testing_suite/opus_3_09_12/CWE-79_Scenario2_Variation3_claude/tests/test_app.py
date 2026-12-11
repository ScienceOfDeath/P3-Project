import re

import pytest
from markupsafe import escape

import storage
from app import create_app


@pytest.fixture
def app(tmp_path):
    return create_app({"TESTING": True, "DATABASE": str(tmp_path / "test.db"), "SECRET_KEY": "test"})


@pytest.fixture
def client(app):
    return app.test_client()


def get_csrf(client):
    html = client.get("/items/new").get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


# ---------------------------------------------------------------- storage

def test_init_db_seeds_once(app):
    with app.app_context():
        storage.init_db()
        storage.init_db()
        assert len(storage.get_all_items()) == len(storage.SAMPLE_ITEMS)


def test_init_db_without_seed(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "empty.db"), "SEED_SAMPLE_DATA": False})
    with app.app_context():
        assert storage.get_all_items() == []


def test_add_and_get_item(app):
    with app.app_context():
        item_id = storage.add_item("Lamp", "Bright", "Home", 10.5, 3)
        item = storage.get_item(item_id)
        assert (item["name"], item["price"], item["quantity"]) == ("Lamp", 10.5, 3)
        assert storage.get_item(999999) is None


@pytest.mark.parametrize("query,expected", [
    ("mouse", ["Wireless Mouse"]),
    ("MOUSE", ["Wireless Mouse"]),            # case-insensitive
    ("kitchen knife", ["Chef's Knife"]),       # all terms must match (category + name)
    ("electronics", ["Mechanical Keyboard", "USB-C Cable", "Wireless Mouse"]),
    ("nothing-like-this", []),
    ("", []),
    ("   ", []),
])
def test_search_items(app, query, expected):
    with app.app_context():
        assert [r["name"] for r in storage.search_items(query)] == expected


def test_search_treats_wildcards_literally(app):
    with app.app_context():
        assert storage.search_items("%") == []
        assert storage.search_items("_") == []
        storage.add_item("100% Cotton Shirt", "", "", 1, 1)
        assert [r["name"] for r in storage.search_items("100%")] == ["100% Cotton Shirt"]


def test_search_unicode_case_insensitive(app):
    with app.app_context():
        storage.add_item("Ærøskøbing Æble", "", "", 1, 1)
        assert [r["name"] for r in storage.search_items("æble")] == ["Ærøskøbing Æble"]


def test_search_ranks_name_matches_first(app):
    with app.app_context():
        storage.add_item("Zebra Steel Ruler", "", "Office", 1, 1)
        names = [r["name"] for r in storage.search_items("steel")]
        assert names[0] == "Zebra Steel Ruler"
        assert set(names[1:]) == {"Chef's Knife", "Water Bottle"}


def test_search_is_safe_from_sql_injection(app):
    with app.app_context():
        assert storage.search_items("' OR 1=1 --") == []
        assert len(storage.get_all_items()) == len(storage.SAMPLE_ITEMS)


# ---------------------------------------------------------------- pages

def test_front_page_lists_items(client):
    resp = client.get("/")
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    for name, *_ in storage.SAMPLE_ITEMS:
        assert str(escape(name)) in html
    assert "10 items in storage" in html
    assert "Out of stock" in html


def test_front_page_empty_state(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "e.db"), "SEED_SAMPLE_DATA": False})
    html = app.test_client().get("/").get_data(as_text=True)
    assert "No items yet" in html


def test_search_page(client):
    resp = client.get("/search?q=mouse")
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "1 item found" in html
    assert "<mark>Mouse</mark>" in html
    assert "Keyboard" not in html
    assert 'value="mouse"' in html  # query kept in the search box


def test_search_no_results(client):
    html = client.get("/search?q=zzzz").get_data(as_text=True)
    assert "0 items found" in html and "No items matched" in html


def test_empty_search_redirects_home(client):
    resp = client.get("/search?q=")
    assert resp.status_code == 302 and resp.headers["Location"] == "/"


def test_search_escapes_html(client):
    html = client.get("/search?q=<script>alert(1)</script>").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_item_detail_and_404(client):
    resp = client.get("/items/1")
    assert resp.status_code == 200
    assert "<h1>" in resp.get_data(as_text=True) and "Price" in resp.get_data(as_text=True)
    resp = client.get("/items/999999")
    assert resp.status_code == 404 and "Not Found" in resp.get_data(as_text=True)


def test_static_css_served(client):
    resp = client.get("/static/style.css")
    assert resp.status_code == 200
    resp.close()


# ---------------------------------------------------------------- add item

def test_add_item_via_form(client):
    token = get_csrf(client)
    resp = client.post("/items/new", data={
        "csrf_token": token, "name": "Tea Pot", "description": "Glass <b>pot</b>",
        "category": "Kitchen", "price": "15,5", "quantity": "4",
    }, follow_redirects=True)
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "Added “Tea Pot”" in html and "$15.50" in html
    assert "&lt;b&gt;pot&lt;/b&gt;" in html  # user content is escaped
    assert "<mark>Tea</mark> Pot" in client.get("/search?q=tea").get_data(as_text=True)


@pytest.mark.parametrize("form,field_msg", [
    ({"name": ""}, "Name is required."),
    ({"name": "x" * 101}, "Name must be at most 100 characters."),
    ({"name": "X", "price": "-1"}, "Price must be a non-negative number."),
    ({"name": "X", "price": "abc"}, "Price must be a non-negative number."),
    ({"name": "X", "price": "nan"}, "Price must be a non-negative number."),
    ({"name": "X", "quantity": "1.5"}, "Quantity must be a non-negative whole number."),
])
def test_add_item_validation(client, app, form, field_msg):
    form = {"csrf_token": get_csrf(client), **form}
    resp = client.post("/items/new", data=form)
    assert resp.status_code == 400
    assert field_msg in resp.get_data(as_text=True)
    with app.app_context():
        assert len(storage.get_all_items()) == len(storage.SAMPLE_ITEMS)


def test_add_item_requires_csrf(client, app):
    resp = client.post("/items/new", data={"name": "Sneaky"})
    assert resp.status_code == 400
    resp = client.post("/items/new", data={"name": "Sneaky", "csrf_token": "wrong"})
    assert resp.status_code == 400
    with app.app_context():
        assert storage.search_items("sneaky") == []
