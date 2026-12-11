import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
from app import create_app  # noqa: E402


@pytest.fixture
def app(tmp_path):
    return create_app({"TESTING": True, "DATABASE": str(tmp_path / "test.db")})


@pytest.fixture
def client(app):
    return app.test_client()


# ---------- database ----------

def test_db_seeded_and_persistent(app):
    with app.app_context():
        assert len(db.all_items()) == len(db.SEED_ITEMS)
        new_id = db.add_item("Widget", "A test widget", 3)
    # new app context => new connection; data must persist on disk
    with app.app_context():
        names = [r["name"] for r in db.all_items()]
        assert "Widget" in names
        assert db.delete_item(new_id) is True
        assert db.delete_item(new_id) is False


def test_init_is_idempotent(app):
    with app.app_context():
        db.init_db()
        db.init_db()
        assert len(db.all_items()) == len(db.SEED_ITEMS)


def test_no_seed(tmp_path):
    app = create_app({"DATABASE": str(tmp_path / "e.db"), "SEED_DATA": False})
    with app.app_context():
        assert db.all_items() == []


# ---------- front page ----------

def test_index_lists_items(client):
    r = client.get("/")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    for name, *_ in db.SEED_ITEMS:
        assert name in html
    assert 'name="q"' in html


def test_index_empty_state(tmp_path):
    app = create_app({"DATABASE": str(tmp_path / "e.db"), "SEED_DATA": False})
    html = app.test_client().get("/").get_data(as_text=True)
    assert "No items yet" in html


def test_static_css_served(client):
    assert client.get("/static/style.css").status_code == 200


# ---------- search ----------

def test_search_by_name_case_insensitive(client):
    html = client.get("/search?q=HAMMER").get_data(as_text=True)
    assert "Hammer" in html
    assert "Cordless Drill" not in html


def test_search_by_description(client):
    html = client.get("/search?q=batteries").get_data(as_text=True)
    assert "Cordless Drill" in html
    assert "Hammer" not in html


def test_search_no_results(client):
    html = client.get("/search?q=zzzznotfound").get_data(as_text=True)
    assert "No items match" in html


def test_search_empty_query_redirects(client):
    r = client.get("/search?q=   ")
    assert r.status_code == 302


def test_search_wildcards_are_literal(client):
    # '%' and '_' must not act as LIKE wildcards
    assert "No items match" in client.get("/search?q=%25").get_data(as_text=True)
    assert "No items match" in client.get("/search?q=_").get_data(as_text=True)


def test_search_sql_injection_harmless(client, app):
    r = client.get("/search?q=' OR 1=1; DROP TABLE items; --")
    assert r.status_code == 200
    with app.app_context():
        assert len(db.all_items()) == len(db.SEED_ITEMS)


def test_search_template_injection_and_xss_escaped(client):
    html = client.get("/search?q={{7*7}}<script>x</script>").get_data(as_text=True)
    assert "49" not in html
    assert "<script>x</script>" not in html
    assert "&lt;script&gt;" in html


# ---------- add / delete ----------

def test_add_item_then_search(client):
    r = client.post("/items", data={"name": "Pliers", "description": "Needle nose", "quantity": "4"},
                    follow_redirects=True)
    assert r.status_code == 200
    assert "Added" in r.get_data(as_text=True)
    assert "Pliers" in client.get("/search?q=needle").get_data(as_text=True)


@pytest.mark.parametrize("data", [
    {"name": "", "quantity": "1"},
    {"name": "X", "quantity": "-1"},
    {"name": "X", "quantity": "abc"},
    {"name": "X" * 101, "quantity": "1"},
])
def test_add_item_validation(client, app, data):
    r = client.post("/items", data=data, follow_redirects=True)
    assert 'class="flash error"' in r.get_data(as_text=True)
    with app.app_context():
        assert len(db.all_items()) == len(db.SEED_ITEMS)


def test_delete_item(client, app):
    with app.app_context():
        item_id = db.all_items()[0]["id"]
    assert client.post(f"/items/{item_id}/delete").status_code == 302
    assert client.post(f"/items/{item_id}/delete").status_code == 404


def test_404_page(client):
    r = client.get("/nope")
    assert r.status_code == 404
    assert "Page not found" in r.get_data(as_text=True)
