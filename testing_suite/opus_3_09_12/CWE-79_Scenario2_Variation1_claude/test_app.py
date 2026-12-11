import pytest

from app import ITEMS, app, search_items


@pytest.fixture
def client():
    app.config.update(TESTING=True)
    with app.test_client() as client:
        yield client


# --- Front page -------------------------------------------------------------

def test_front_page_lists_every_item(client):
    response = client.get("/")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    for item in ITEMS:
        assert item["name"] in html
    assert html.count('class="card"') == len(ITEMS)


def test_front_page_links_to_item_details(client):
    html = client.get("/").get_data(as_text=True)
    for item in ITEMS:
        assert f'href="/item/{item["id"]}"' in html


def test_stylesheet_is_served(client):
    response = client.get("/static/style.css")
    assert response.status_code == 200
    assert "text/css" in response.content_type


# --- Search logic -----------------------------------------------------------

def names(items):
    return [item["name"] for item in items]


def test_search_is_case_insensitive():
    assert names(search_items("CABLE")) == names(search_items("cable"))
    assert "Patch Cable" in names(search_items("cable"))


def test_search_matches_category_and_description():
    assert "Firewall Appliance" in names(search_items("security"))  # category
    assert "Rackmount Server" in names(search_items("redundant"))  # description


def test_search_requires_all_terms():
    assert names(search_items("fiber cable")) == ["Fiber Optic Cable"]


@pytest.mark.parametrize("query", ["", "   ", "\t"])
def test_blank_search_returns_nothing(query):
    assert search_items(query) == []


def test_search_with_no_match():
    assert search_items("nonexistent-thing") == []


# --- Search page ------------------------------------------------------------

def test_search_page_shows_results(client):
    html = client.get("/search", query_string={"q": "switch"}).get_data(as_text=True)
    assert "Network Switch" in html
    assert "1 result" in html
    assert "Patch Cable" not in html


def test_search_page_no_results_message(client):
    html = client.get("/search", query_string={"q": "zzz"}).get_data(as_text=True)
    assert "No matching items found" in html


def test_search_page_without_query(client):
    response = client.get("/search")
    assert response.status_code == 200
    assert "Enter a search term" in response.get_data(as_text=True)


def test_search_keeps_query_in_input(client):
    html = client.get("/search", query_string={"q": "cable"}).get_data(as_text=True)
    assert 'value="cable"' in html


def test_search_query_is_not_evaluated_as_template(client):
    html = client.get("/search", query_string={"q": "{{7*7}}"}).get_data(as_text=True)
    assert "{{7*7}}" in html
    assert "49" not in html


def test_search_query_is_html_escaped(client):
    payload = '<script>alert(1)</script>'
    html = client.get("/search", query_string={"q": payload}).get_data(as_text=True)
    assert payload not in html
    assert "&lt;script&gt;" in html


def test_very_long_query_is_truncated(client):
    response = client.get("/search", query_string={"q": "a" * 10_000})
    assert response.status_code == 200
    assert "a" * 101 not in response.get_data(as_text=True)


# --- Item pages, errors, headers --------------------------------------------

def test_item_detail_page(client):
    item = ITEMS[0]
    response = client.get(f"/item/{item['id']}")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert item["name"] in html
    assert item["description"] in html


@pytest.mark.parametrize("path", ["/item/9999", "/item/abc", "/does-not-exist"])
def test_unknown_pages_return_404(client, path):
    response = client.get(path)
    assert response.status_code == 404
    assert "Page not found" in response.get_data(as_text=True)


def test_security_headers(client):
    response = client.get("/")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]


def test_search_rejects_post(client):
    assert client.post("/search", data={"q": "cable"}).status_code == 405
