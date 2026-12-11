import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app  # noqa: E402
import storage  # noqa: E402


@pytest.fixture
def app(tmp_path):
    return create_app({"TESTING": True, "DATABASE": str(tmp_path / "test.db")})


@pytest.fixture
def client(app):
    return app.test_client()


# --- Storage ---------------------------------------------------------------

def test_seed_runs_once(app):
    with app.app_context():
        assert len(storage.all_items()) == len(storage.SAMPLE_ITEMS)
        storage.init_db()
        assert len(storage.all_items()) == len(storage.SAMPLE_ITEMS)


def test_add_item_persists_across_app_instances(tmp_path):
    db = str(tmp_path / "persist.db")
    first = create_app({"TESTING": True, "DATABASE": db, "SEED_DATA": False})
    with first.app_context():
        storage.add_item("Lamp", "bright", "Home", 10)
    second = create_app({"TESTING": True, "DATABASE": db, "SEED_DATA": False})
    with second.app_context():
        assert [r["name"] for r in storage.all_items()] == ["Lamp"]


def test_newest_item_listed_first(app):
    with app.app_context():
        storage.add_item("Brand New Thing")
        assert storage.all_items()[0]["name"] == "Brand New Thing"


# --- Search ----------------------------------------------------------------

def names(rows):
    return [r["name"] for r in rows]


@pytest.mark.parametrize(
    "query, expected",
    [
        ("mouse", ["Wireless Mouse"]),
        ("MOUSE", ["Wireless Mouse"]),          # case-insensitive
        ("kitchen", ["Chef's Knife", "Coffee Mug"]),  # category match
        ("dishwasher", ["Coffee Mug"]),          # description match
        ("steel knife", ["Chef's Knife"]),       # all words must match
        ("nothing-matches-this", []),
        ("   ", []),
    ],
)
def test_search_items(app, query, expected):
    with app.app_context():
        assert names(storage.search_items(query)) == expected


def test_search_name_matches_rank_first(app):
    with app.app_context():
        storage.add_item("Steel Bottle", "", "Kitchen")
        # "steel" is in the name of Steel Bottle and only in the
        # description of Chef's Knife / Fountain Pen.
        assert names(storage.search_items("steel"))[0] == "Steel Bottle"


def test_search_treats_wildcards_literally(app):
    with app.app_context():
        assert storage.search_items("%") == []
        assert storage.search_items("_") == []
        storage.add_item("100% Cotton_Tee")
        assert names(storage.search_items("%")) == ["100% Cotton_Tee"]
        assert names(storage.search_items("n_t")) == ["100% Cotton_Tee"]


def test_search_is_sql_injection_safe(app):
    with app.app_context():
        assert storage.search_items("'; DROP TABLE items; --") == []
        assert len(storage.all_items()) == len(storage.SAMPLE_ITEMS)


# --- Routes ----------------------------------------------------------------

def test_index_shows_all_items(client):
    res = client.get("/")
    assert res.status_code == 200
    body = res.get_data(as_text=True)
    for name, *_ in storage.SAMPLE_ITEMS:
        assert name.replace("'", "&#39;") in body
    assert "10 items in storage" in body
    assert "/static/style.css" in body


def test_search_route_filters(client):
    res = client.get("/search?q=yoga")
    body = res.get_data(as_text=True)
    assert res.status_code == 200
    assert "Yoga Mat" in body
    assert "Wireless Mouse" not in body
    assert "1 item found" in body


def test_search_route_no_results(client):
    body = client.get("/search?q=xyzzy").get_data(as_text=True)
    assert "No items match your search" in body
    assert "0 items found" in body


def test_empty_search_redirects_home(client):
    res = client.get("/search?q=")
    assert res.status_code == 302
    assert res.headers["Location"].endswith("/")
    assert client.get("/search").status_code == 302


def test_search_query_is_escaped(client):
    body = client.get("/search?q=<script>alert(1)</script>").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in body
    assert "&lt;script&gt;" in body


def test_overlong_query_is_truncated(client):
    res = client.get("/search?q=" + "a" * 5000)
    assert res.status_code == 200


def test_create_item(client):
    res = client.post(
        "/items",
        data={"name": "Tea Pot", "description": "Cast iron", "category": "Kitchen", "price": "35.5"},
        follow_redirects=True,
    )
    body = res.get_data(as_text=True)
    assert res.status_code == 200
    assert "Added &#34;Tea Pot&#34;." in body or 'Added "Tea Pot".' in body
    assert "35.50 kr." in body
    assert "Tea Pot" in client.get("/search?q=cast iron").get_data(as_text=True)


@pytest.mark.parametrize(
    "data, error",
    [
        ({"name": ""}, "Name is required."),
        ({"name": "   "}, "Name is required."),
        ({"name": "x", "price": "abc"}, "Price must be a number"),
        ({"name": "x", "price": "-1"}, "Price must be a number"),
        ({"name": "x", "price": "nan"}, "Price must be a number"),
        ({"name": "x", "price": "inf"}, "Price must be a number"),
        ({"name": "x" * 101}, "Name must be at most 100 characters."),
    ],
)
def test_create_item_validation(client, app, data, error):
    body = client.post("/items", data=data, follow_redirects=True).get_data(as_text=True)
    assert error in body
    with app.app_context():
        assert len(storage.all_items()) == len(storage.SAMPLE_ITEMS)


def test_items_route_rejects_get(client):
    assert client.get("/items").status_code == 405


def test_404_page(client):
    res = client.get("/does-not-exist")
    assert res.status_code == 404
    assert "Page not found" in res.get_data(as_text=True)
