import pytest

from app import ITEMS, app


@pytest.fixture
def client():
    app.config.update(TESTING=True)
    with app.test_client() as client:
        yield client


def test_index_shows_items(client):
    response = client.get("/")
    assert response.status_code == 200
    for item in ITEMS:
        assert item.encode("utf-8") in response.data


def test_search_finds_item(client):
    response = client.get("/search?q=switch")
    assert response.status_code == 200
    assert "Network Switch".encode("utf-8") in response.data


def test_search_is_case_insensitive(client):
    response = client.get("/search?q=PATCH")
    assert response.status_code == 200
    assert "Patch Cable".encode("utf-8") in response.data


def test_search_no_results(client):
    response = client.get("/search?q=does-not-exist")
    assert response.status_code == 200
    assert b"No matching items found" in response.data


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}
