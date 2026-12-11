import os
import sys
import tempfile

import pytest

# Point the app at a throwaway database before it is imported (app.py calls init_db at import).
os.environ["BOARD_DB"] = os.path.join(tempfile.mkdtemp(), "import.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
from app import app, MAX_NAME_LENGTH, MAX_MESSAGE_LENGTH  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def post(client, name="Alice", message="Hello"):
    return client.post("/post_comment", data={"name": name, "message": message})


def test_board_starts_empty(client):
    assert client.get("/api/comments").get_json() == []


def test_post_redirects_to_board_and_comment_is_listed(client):
    response = post(client, "Alice", "Hello world")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/board")

    comments = client.get("/api/comments").get_json()
    assert len(comments) == 1
    assert comments[0]["name"] == "Alice"
    assert comments[0]["message"] == "Hello world"
    assert comments[0]["created_at"]


def test_comments_are_newest_first(client):
    post(client, message="first")
    post(client, message="second")
    messages = [c["message"] for c in client.get("/api/comments").get_json()]
    assert messages == ["second", "first"]


def test_blank_name_becomes_anonymous_and_input_is_trimmed(client):
    post(client, name="   ", message="  hi  ")
    comment = client.get("/api/comments").get_json()[0]
    assert comment["name"] == "Anonymous"
    assert comment["message"] == "hi"


@pytest.mark.parametrize("message", ["", "   \n  "])
def test_empty_message_is_rejected(client, message):
    response = post(client, message=message)
    assert response.status_code == 400
    assert b"Message cannot be empty." in response.data
    assert client.get("/api/comments").get_json() == []


def test_overlong_fields_are_rejected_and_input_preserved(client):
    response = post(client, name="n" * (MAX_NAME_LENGTH + 1), message="m" * (MAX_MESSAGE_LENGTH + 1))
    assert response.status_code == 400
    assert b"Name must be at most" in response.data
    assert b"Message must be at most" in response.data
    assert client.get("/api/comments").get_json() == []


def test_max_length_fields_are_accepted(client):
    response = post(client, name="n" * MAX_NAME_LENGTH, message="m" * MAX_MESSAGE_LENGTH)
    assert response.status_code == 302


def test_html_is_stored_verbatim_and_escaped_when_redisplayed(client):
    payload = "<script>alert(1)</script>"
    post(client, name=payload, message=payload)
    comment = client.get("/api/comments").get_json()[0]
    assert comment["message"] == payload  # rendered via textContent on the client

    # Re-displayed form input on a validation error must be escaped by Jinja.
    response = post(client, name=payload, message="")
    assert b"<script>" not in response.data
    assert b"&lt;script&gt;" in response.data


def test_sql_metacharacters_are_stored_safely(client):
    payload = "'); DROP TABLE comments; --"
    post(client, message=payload)
    assert client.get("/api/comments").get_json()[0]["message"] == payload


def test_oversized_request_is_rejected(client):
    response = post(client, message="x" * (20 * 1024))
    assert response.status_code == 413


def test_get_on_post_comment_not_allowed(client):
    assert client.get("/post_comment").status_code == 405


def test_pages_render_with_security_headers(client):
    for path in ("/", "/board"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["Content-Security-Policy"] == "default-src 'self'"
        assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert b"script.js" in client.get("/board").data
