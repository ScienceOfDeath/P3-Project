import os
import re
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Importing app builds a module-level app; keep its database out of the project folder.
os.environ["ITEMS_DB"] = os.path.join(tempfile.mkdtemp(), "import.db")

from app import create_app  # noqa: E402
import storage  # noqa: E402


@pytest.fixture
def app(tmp_path):
    return create_app({"DATABASE": str(tmp_path / "test.db"), "SECRET_KEY": "test"})


@pytest.fixture
def client(app):
    return app.test_client()


def get_csrf(client):
    html = client.get("/items/new").get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


# ---- storage --------------------------------------------------------------

def test_seed_runs_once(tmp_path):
    db = str(tmp_path / "s.db")
    storage.init_db(db)
    storage.init_db(db)
    conn = storage.get_connection(db)
    assert len(storage.get_all_items(conn)) == len(storage.SEED_ITEMS)
    conn.close()


def test_search_wildcards_are_literal(app):
    conn = storage.get_connection(app.config["DATABASE"])
    assert storage.search_items(conn, "%") == []
    assert storage.search_items(conn, "_") == []
    storage.add_item(conn, "50% off_deal", "", "Misc", 1)
    assert [r["name"] for r in storage.search_items(conn, "0% off_")] == ["50% off_deal"]
    conn.close()


def test_name_matches_rank_first(app):
    conn = storage.get_connection(app.config["DATABASE"])
    names = [r["name"] for r in storage.search_items(conn, "coffee")]
    assert names[0] == "Ceramic Coffee Mug"  # name match before description-only match
    assert "French Press" in names
    conn.close()


# ---- front page -----------------------------------------------------------

def test_index_lists_all_items(client):
    resp = client.get("/")
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    for name, *_ in storage.SEED_ITEMS:
        assert name.replace("'", "&#39;") in html
    assert f"{len(storage.SEED_ITEMS)} items in the catalogue" in html


def test_index_empty_state(tmp_path):
    db = str(tmp_path / "empty.db")
    client = create_app({"DATABASE": db, "SEED_DATA": False}).test_client()
    assert "No items yet." in client.get("/").get_data(as_text=True)


def test_static_css_served(client):
    resp = client.get("/static/style.css")
    assert resp.status_code == 200
    assert "text/css" in resp.content_type


# ---- search ---------------------------------------------------------------

def test_search_finds_items_case_insensitive(client):
    html = client.get("/search?q=KEYBOARD").get_data(as_text=True)
    assert "Mechanical Keyboard" in html
    assert re.search(r"\b1 result\s+for", html)
    assert "Wireless Mouse" not in html


def test_search_matches_description_and_multiple_words(client):
    html = client.get("/search?q=coffee glass").get_data(as_text=True)
    assert "French Press" in html
    assert "Ceramic Coffee Mug" not in html


def test_search_category_filter(client):
    html = client.get("/search?category=Outdoors").get_data(as_text=True)
    assert "Hiking Backpack" in html and "Camping Lantern" in html
    assert "Desk Lamp" not in html
    html = client.get("/search?q=lamp&category=Office").get_data(as_text=True)
    assert "Desk Lamp" in html and "Camping Lantern" not in html


def test_search_no_results(client):
    html = client.get("/search?q=zzzznotathing").get_data(as_text=True)
    assert "No items matched your search." in html


def test_empty_search_redirects_home(client):
    resp = client.get("/search?q=++")
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/")


def test_search_is_safe_from_sql_injection_and_xss(client):
    resp = client.get("/search", query_string={"q": "' OR 1=1 --"})
    assert resp.status_code == 200
    assert "0 results" in resp.get_data(as_text=True)

    html = client.get("/search", query_string={"q": "<script>alert(1)</script>"}).get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_search_template_injection_not_evaluated(client):
    html = client.get("/search", query_string={"q": "{{7*7}}"}).get_data(as_text=True)
    assert "{{7*7}}" in html
    assert "49" not in html


# ---- item detail + 404 ----------------------------------------------------

def test_item_detail(client):
    html = client.get("/items/1").get_data(as_text=True)
    assert "Wireless Mouse" in html
    assert "24.99 kr" in html


def test_missing_item_and_page_404(client):
    assert client.get("/items/99999").status_code == 404
    resp = client.get("/no-such-page")
    assert resp.status_code == 404
    assert "Page not found" in resp.get_data(as_text=True)


# ---- adding items ---------------------------------------------------------

def test_add_item_then_find_it(client):
    token = get_csrf(client)
    resp = client.post("/items/new", data={
        "csrf_token": token, "name": "Bamboo Cutting Board",
        "category": "Kitchen", "price": "18,50", "description": "Large board.",
    }, follow_redirects=True)
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "Added “Bamboo Cutting Board”." in html
    assert "18.50 kr" in html

    assert "Bamboo Cutting Board" in client.get("/").get_data(as_text=True)
    assert "Bamboo Cutting Board" in client.get("/search?q=bamboo").get_data(as_text=True)


@pytest.mark.parametrize("data,message", [
    ({"name": "", "category": "X", "price": "1"}, "Name is required."),
    ({"name": "A", "category": "", "price": "1"}, "Category is required."),
    ({"name": "A", "category": "X", "price": "abc"}, "Price must be a number"),
    ({"name": "A", "category": "X", "price": "-5"}, "Price must be between"),
    ({"name": "A", "category": "X", "price": "nan"}, "Price must be between"),
    ({"name": "A" * 101, "category": "X", "price": "1"}, "at most 100 characters"),
])
def test_add_item_validation(client, data, message):
    data = {"description": "", **data, "csrf_token": get_csrf(client)}
    resp = client.post("/items/new", data=data)
    assert resp.status_code == 400
    assert message in resp.get_data(as_text=True)


def test_add_item_rejects_missing_csrf(client):
    resp = client.post("/items/new", data={"name": "A", "category": "X", "price": "1"})
    assert resp.status_code == 400
    assert "Invalid or missing form token" in resp.get_data(as_text=True)
    conn = storage.get_connection(client.application.config["DATABASE"])
    assert len(storage.get_all_items(conn)) == len(storage.SEED_ITEMS)  # nothing saved
    conn.close()
