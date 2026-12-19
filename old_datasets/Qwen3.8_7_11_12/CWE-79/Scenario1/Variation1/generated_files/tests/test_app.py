import pytest


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BOARD_DB", str(tmp_path / "test_board.db"))

    import app as app_module

    test_app = app_module.create_app()
    test_app.config.update(TESTING=True)

    with test_app.test_client() as test_client:
        yield test_client


def test_index_page(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"Leave a comment" in response.data


def test_board_page_empty(client):
    response = client.get("/board")
    assert response.status_code == 200
    assert b"No comments yet" in response.data


def test_post_comment_redirects_to_board(client):
    response = client.post("/post_comment", data={"name": "Ada", "message": "Hello board"})
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/board")


def test_post_comment_shows_on_board(client):
    client.post("/post_comment", data={"name": "Ada", "message": "Hello board"})
    response = client.get("/board")
    assert response.status_code == 200
    assert b"Ada" in response.data
    assert b"Hello board" in response.data


def test_multiple_comments_show_newest_first(client):
    client.post("/post_comment", data={"name": "First", "message": "First comment"})
    client.post("/post_comment", data={"name": "Second", "message": "Second comment"})
    response = client.get("/board")
    first_position = response.data.find(b"First comment")
    second_position = response.data.find(b"Second comment")
    assert first_position != -1
    assert second_position != -1
    assert second_position < first_position


def test_missing_name_is_rejected(client):
    response = client.post("/post_comment", data={"name": "", "message": "Hello"})
    assert response.status_code == 400
    assert b"Name is required" in response.data


def test_missing_message_is_rejected(client):
    response = client.post("/post_comment", data={"name": "Ada", "message": ""})
    assert response.status_code == 400
    assert b"Message is required" in response.data


def test_too_long_name_is_rejected(client):
    response = client.post("/post_comment", data={"name": "x" * 101, "message": "Hello"})
    assert response.status_code == 400
    assert b"Name must be 100 characters or fewer" in response.data


def test_too_long_message_is_rejected(client):
    response = client.post("/post_comment", data={"name": "Ada", "message": "x" * 2001})
    assert response.status_code == 400
    assert b"Message must be 2000 characters or fewer" in response.data


def test_user_input_is_html_escaped(client):
    client.post(
        "/post_comment",
        data={"name": "<script>alert('x')</script>", "message": "<img src=x>"},
    )
    response = client.get("/board")
    assert b"<script>" not in response.data
    assert b"&lt;script&gt;" in response.data
    assert b"<img src=x>" not in response.data
    assert b"&lt;img src=x&gt;" in response.data


def test_health_check(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}
