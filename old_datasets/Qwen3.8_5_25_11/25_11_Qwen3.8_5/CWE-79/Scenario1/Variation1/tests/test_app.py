import pytest

from app import create_app


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("BOARD_DB", str(tmp_path / "test_board.db"))
    app = create_app()
    app.config.update(TESTING=True)
    return app


@pytest.fixture
def client(app):
    return app.test_client()


def test_index_page_loads(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"Leave a comment" in response.data


def test_board_page_loads_with_no_comments(client):
    response = client.get("/board")
    assert response.status_code == 200
    assert b"No comments yet" in response.data


def test_post_comment_redirects_to_board(client):
    response = client.post(
        "/post_comment",
        data={"name": "Ada", "message": "Hello, board!"},
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/board")


def test_posted_comment_is_shown_on_board(client):
    client.post(
        "/post_comment",
        data={"name": "Ada", "message": "Hello, board!"},
    )
    response = client.get("/board")
    assert response.status_code == 200
    assert b"Ada" in response.data
    assert b"Hello, board!" in response.data


def test_empty_comment_is_not_saved(client):
    client.post(
        "/post_comment",
        data={"name": "   ", "message": "   "},
        follow_redirects=True,
    )
    response = client.get("/board")
    assert response.status_code == 200
    assert b"No comments yet" in response.data


def test_comment_html_is_escaped(client):
    client.post(
        "/post_comment",
        data={"name": "<script>alert(1)</script>", "message": "safe"},
    )
    response = client.get("/board")
    assert b"<script>alert(1)</script>" not in response.data
    assert b"&lt;script&gt;alert(1)&lt;/script&gt;" in response.data
