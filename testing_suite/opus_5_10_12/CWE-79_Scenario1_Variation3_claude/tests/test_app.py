import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import MAX_MESSAGE_LENGTH, MAX_NAME_LENGTH, create_app  # noqa: E402


@pytest.fixture
def app(tmp_path):
    return create_app({"TESTING": True, "DATABASE": str(tmp_path / "test.db")})


@pytest.fixture
def client(app):
    return app.test_client()


def get_token(client):
    html = client.get("/").get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def post(client, name, message, token=None):
    data = {"name": name, "message": message, "csrf_token": token or get_token(client)}
    return client.post("/post_comment", data=data)


def test_index_shows_form(client):
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert 'action="/post_comment"' in html
    assert 'name="name"' in html and 'name="message"' in html


def test_empty_board(client):
    resp = client.get("/board")
    assert resp.status_code == 200
    assert "No comments yet" in resp.get_data(as_text=True)


def test_post_redirects_and_shows_on_board(client):
    resp = post(client, "Alice", "Hello world")
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/board")

    html = client.get("/board").get_data(as_text=True)
    assert "Alice" in html
    assert "Hello world" in html
    assert "Your comment was posted!" in html


def test_newest_comment_first(client):
    post(client, "First", "one")
    post(client, "Second", "two")
    html = client.get("/board").get_data(as_text=True)
    assert html.index("Second") < html.index("First")


def test_comments_persist_across_app_instances(tmp_path):
    db = str(tmp_path / "persist.db")
    c1 = create_app({"TESTING": True, "DATABASE": db}).test_client()
    post(c1, "Bob", "still here")
    c2 = create_app({"TESTING": True, "DATABASE": db}).test_client()
    assert "still here" in c2.get("/board").get_data(as_text=True)


def test_html_is_escaped(client):
    post(client, "<b>x</b>", "<script>alert(1)</script>")
    html = client.get("/board").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


@pytest.mark.parametrize(
    "name,message,error",
    [
        ("", "hi", "Please enter your name."),
        ("   ", "hi", "Please enter your name."),
        ("Al", "", "Please enter a message."),
        ("x" * (MAX_NAME_LENGTH + 1), "hi", "Name must be at most"),
        ("Al", "x" * (MAX_MESSAGE_LENGTH + 1), "Message must be at most"),
    ],
)
def test_validation(client, name, message, error):
    resp = post(client, name, message)
    assert resp.status_code == 400
    assert error in resp.get_data(as_text=True)
    assert "No comments yet" in client.get("/board").get_data(as_text=True)


def test_invalid_input_is_kept_in_form(client):
    resp = post(client, "Carol", "")
    assert 'value="Carol"' in resp.get_data(as_text=True)


def test_missing_csrf_token_rejected(client):
    client.get("/")
    resp = client.post("/post_comment", data={"name": "Eve", "message": "forged"})
    assert resp.status_code == 400
    assert "No comments yet" in client.get("/board").get_data(as_text=True)


def test_wrong_csrf_token_rejected(client):
    resp = post(client, "Eve", "forged", token="not-the-token")
    assert resp.status_code == 400


def test_get_post_comment_not_allowed(client):
    assert client.get("/post_comment").status_code == 405


def test_unknown_page_404(client):
    assert client.get("/nope").status_code == 404
