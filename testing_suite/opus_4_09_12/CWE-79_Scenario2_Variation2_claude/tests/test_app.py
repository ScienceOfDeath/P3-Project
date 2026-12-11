import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402
from app import create_app  # noqa: E402


@pytest.fixture
def app(tmp_path):
    return create_app({"TESTING": True, "DATABASE": str(tmp_path / "test.db")})


@pytest.fixture
def client(app):
    return app.test_client()


def get_csrf(client):
    html = client.get("/").get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def post_item(client, **fields):
    data = {"name": "", "description": "", "category": "", "quantity": "0"}
    data.update(fields)
    data["csrf_token"] = get_csrf(client)
    return client.post("/items", data=data)


# ---- Database ---------------------------------------------------------------

def test_database_seeded_and_idempotent(app):
    with app.app_context():
        assert len(db.all_items()) == len(db.SEED_ITEMS)
        db.init_db()
        assert len(db.all_items()) == len(db.SEED_ITEMS)


def test_database_unseeded(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "e.db"), "SEED_DB": False})
    with app.app_context():
        assert db.all_items() == []


def test_add_get_delete(app):
    with app.app_context():
        item_id = db.add_item("Widget", "A thing", "Misc", 2)
        assert db.get_item(item_id)["name"] == "Widget"
        assert db.delete_item(item_id) is True
        assert db.get_item(item_id) is None
        assert db.delete_item(item_id) is False


def test_persists_across_app_instances(tmp_path):
    cfg = {"TESTING": True, "DATABASE": str(tmp_path / "p.db")}
    with create_app(cfg).app_context():
        db.add_item("Persistent", "", "", 1)
    with create_app(cfg).app_context():
        assert any(i["name"] == "Persistent" for i in db.all_items())


# ---- Front page -------------------------------------------------------------

def test_index_lists_items(client):
    resp = client.get("/")
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    for name, *_ in db.SEED_ITEMS:
        assert name in html
    assert 'action="/search"' in html


def test_static_css_served(client):
    resp = client.get("/static/style.css")
    assert resp.status_code == 200
    assert "text/css" in resp.content_type


def test_add_item_via_form(client):
    resp = post_item(client, name="Ladder", category="Access", quantity="3")
    assert resp.status_code == 302
    html = client.get("/").get_data(as_text=True)
    assert "Ladder" in html
    assert "Added" in html  # flash message


def test_add_item_validation(client):
    resp = post_item(client, name="   ", quantity="-5")
    html = resp.get_data(as_text=True)
    assert resp.status_code == 400
    assert "Name is required." in html
    assert "Quantity must be a whole number" in html


def test_post_without_csrf_rejected(client):
    resp = client.post("/items", data={"name": "Sneaky"})
    assert resp.status_code == 400
    assert "Sneaky" not in client.get("/").get_data(as_text=True)


def test_delete_item_via_form(client, app):
    with app.app_context():
        item_id = db.add_item("Doomed", "", "", 1)
    token = get_csrf(client)
    resp = client.post(f"/items/{item_id}/delete", data={"csrf_token": token})
    assert resp.status_code == 302
    with app.app_context():
        assert db.get_item(item_id) is None
    assert client.post(f"/items/{item_id}/delete", data={"csrf_token": token}).status_code == 404


def test_item_detail_and_404(client):
    assert client.get("/items/1").status_code == 200
    resp = client.get("/items/99999")
    assert resp.status_code == 404
    assert "Not Found" in resp.get_data(as_text=True)


def test_html_is_escaped(client):
    post_item(client, name="<script>alert(1)</script>")
    html = client.get("/").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


# ---- Search -----------------------------------------------------------------

def search(client, q):
    return client.get("/search", query_string={"q": q})


def test_search_by_name_case_insensitive(client):
    html = search(client, "HAMMER").get_data(as_text=True)
    assert "Hammer" in html
    assert "Cordless Drill" not in html


def test_search_by_category_and_description(client):
    html = search(client, "safety").get_data(as_text=True)
    assert "Safety Goggles" in html and "Work Gloves" in html
    html = search(client, "batteries").get_data(as_text=True)
    assert "Cordless Drill" in html


def test_search_no_results(client):
    html = search(client, "zzznotthere").get_data(as_text=True)
    assert "No items match" in html


def test_search_empty_redirects_home(client):
    resp = search(client, "   ")
    assert resp.status_code == 302


def test_search_wildcards_are_literal(client):
    html = search(client, "%").get_data(as_text=True)
    assert "No items match" in html
    post_item(client, name="100% Wool")
    html = search(client, "%").get_data(as_text=True)
    assert "100% Wool" in html and "Hammer" not in html


def test_search_sql_injection_safe(client):
    resp = search(client, "' OR 1=1 --")
    assert resp.status_code == 200
    assert "No items match" in resp.get_data(as_text=True)


def test_search_template_injection_safe(client):
    html = search(client, "{{ 7*7 }}").get_data(as_text=True)
    assert "49" not in html
    assert "{{ 7*7 }}" in html


def test_search_finds_newly_added_item(client):
    post_item(client, name="Spirit Level", description="600 mm aluminium")
    html = search(client, "aluminium").get_data(as_text=True)
    assert "Spirit Level" in html
