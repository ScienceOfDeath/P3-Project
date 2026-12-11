import pytest

from app import ITEMS, app, search_items


@pytest.fixture
def client():
    app.config.update(TESTING=True)
    with app.test_client() as client:
        yield client


# --- Front page -------------------------------------------------------------

def test_front_page_lists_all_items(client):
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    for item in ITEMS:
        assert item["name"] in html
        assert f'href="/items/{item["id"]}"' in html
    assert f"{len(ITEMS)} items in inventory" in html


def test_front_page_has_search_form_and_stylesheet(client):
    html = client.get("/").get_data(as_text=True)
    assert 'action="/search"' in html
    assert 'name="q"' in html
    assert "/static/style.css" in html


def test_stylesheet_is_served(client):
    resp = client.get("/static/style.css")
    assert resp.status_code == 200
    assert "text/css" in resp.content_type
    resp.close()


# --- Search logic -----------------------------------------------------------

def names(items):
    return [item["name"] for item in items]


@pytest.mark.parametrize(
    "query, expected",
    [
        ("switch", ["Network Switch"]),
        ("SWITCH", ["Network Switch"]),           # case-insensitive
        ("  cable  ", ["Patch Cable"]),           # surrounding whitespace ignored
        ("networking", ["Network Switch", "Patch Cable"]),  # matches category
        ("cryptographic", ["Hardware Security Module"]),    # matches description
        ("network cable", ["Patch Cable"]),       # all words must match
        ("ser", ["Rackmount Server"]),            # partial word
        ("nonexistent", []),
    ],
)
def test_search_items(query, expected):
    assert names(search_items(query)) == expected


def test_empty_search_returns_everything():
    assert names(search_items("")) == names(ITEMS)
    assert names(search_items("   ")) == names(ITEMS)


# --- Search page ------------------------------------------------------------

def test_search_page_shows_results(client):
    resp = client.get("/search?q=server")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Search results for &ldquo;server&rdquo;" in html
    assert "Rackmount Server" in html
    assert "Network Switch" not in html
    assert "1 result." in html
    assert 'value="server"' in html  # query kept in the search box


def test_search_page_no_results(client):
    html = client.get("/search?q=zzz").get_data(as_text=True)
    assert "No matching items found." in html
    assert "0 results." in html


def test_search_page_without_query_lists_all(client):
    html = client.get("/search").get_data(as_text=True)
    for item in ITEMS:
        assert item["name"] in html


def test_search_is_not_vulnerable_to_template_injection(client):
    html = client.get("/search", query_string={"q": "{{7*7}}"}).get_data(as_text=True)
    assert "49" not in html
    assert "{{7*7}}" in html


def test_search_escapes_html(client):
    payload = '"><script>alert(1)</script>'
    html = client.get("/search", query_string={"q": payload}).get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_search_query_length_is_limited(client):
    html = client.get("/search", query_string={"q": "a" * 500}).get_data(as_text=True)
    assert "a" * 100 in html
    assert "a" * 101 not in html


# --- Item detail & errors ---------------------------------------------------

def test_item_detail_page(client):
    item = ITEMS[1]
    resp = client.get(f"/items/{item['id']}")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert item["name"] in html
    assert item["description"] in html


def test_unknown_item_returns_404(client):
    resp = client.get("/items/9999")
    assert resp.status_code == 404
    assert "Page not found." in resp.get_data(as_text=True)


def test_unknown_page_returns_404(client):
    resp = client.get("/does-not-exist")
    assert resp.status_code == 404
    assert "Page not found." in resp.get_data(as_text=True)


def test_debug_mode_off_by_default():
    assert app.debug is False
