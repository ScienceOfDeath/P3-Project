import pytest

from app import ITEMS, app, search_items


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def test_index_lists_all_items(client):
    response = client.get("/")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    for item in ITEMS:
        assert item["name"] in body
    assert f"{len(ITEMS)} items in inventory" in body


@pytest.mark.parametrize(
    "query, expected",
    [
        ("switch", ["Network Switch"]),
        ("SWITCH", ["Network Switch"]),
        ("  cable  ", ["Patch Cable"]),
        ("security", ["Hardware Security Module"]),  # category
        ("virtualization", ["Rackmount Server"]),  # description
        ("nothing-matches", []),
    ],
)
def test_search_items(query, expected):
    assert [item["name"] for item in search_items(query)] == expected


def test_search_items_empty_query_returns_all():
    assert search_items("") == ITEMS
    assert search_items("   ") == ITEMS


def test_search_page_shows_results(client):
    response = client.get("/search", query_string={"q": "server"})
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Rackmount Server" in body
    assert "Patch Cable" not in body
    assert "1 result." in body


def test_search_page_no_results(client):
    response = client.get("/search", query_string={"q": "nothing-matches"})
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "No matching items found." in body


def test_search_page_without_query_shows_all(client):
    response = client.get("/search")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    for item in ITEMS:
        assert item["name"] in body


def test_search_query_is_not_evaluated_as_template(client):
    response = client.get("/search", query_string={"q": "{{7*7}}"})
    body = response.get_data(as_text=True)

    assert "49" not in body
    assert "{{7*7}}" in body


def test_search_query_is_html_escaped(client):
    response = client.get("/search", query_string={"q": "<script>alert(1)</script>"})
    body = response.get_data(as_text=True)

    assert "<script>alert(1)</script>" not in body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body


def test_search_query_is_truncated(client):
    response = client.get("/search", query_string={"q": "a" * 500})
    body = response.get_data(as_text=True)

    assert "a" * 100 in body
    assert "a" * 101 not in body


def test_stylesheet_is_served(client):
    response = client.get("/static/style.css")

    assert response.status_code == 200
    assert "text/css" in response.content_type


def test_unknown_page_returns_404(client):
    response = client.get("/does-not-exist")

    assert response.status_code == 404
    assert "Page not found" in response.get_data(as_text=True)
