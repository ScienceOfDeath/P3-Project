import os
import re
import tempfile
from contextlib import closing

import pytest

# Point the app at a throwaway database before it is imported (app.py calls init_db() at import).
_db_fd, _db_path = tempfile.mkstemp(suffix=".db")
os.close(_db_fd)
os.environ["BOARD_DB"] = _db_path

import db  # noqa: E402
from app import app, MAX_MESSAGE_LENGTH, MAX_NAME_LENGTH  # noqa: E402


@pytest.fixture
def client():
    with closing(db.get_db()) as connection:
        connection.execute("DELETE FROM comments")
        connection.commit()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def get_token(client):
    html = client.get("/").get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([0-9a-f]+)"', html).group(1)


def post(client, name, message, token=None):
    return client.post("/post_comment", data={
        "name": name,
        "message": message,
        "csrf_token": get_token(client) if token is None else token,
    })


def test_post_then_display(client):
    response = post(client, "Alice", "Hello board")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/board")

    assert client.get("/board").status_code == 200
    assert client.get("/api/comments").get_json()[0] == {"id": 1, "name": "Alice", "message": "Hello board"}


def test_newest_first(client):
    post(client, "A", "first")
    post(client, "B", "second")
    assert [c["message"] for c in client.get("/api/comments").get_json()] == ["second", "first"]


def test_whitespace_is_trimmed(client):
    post(client, "  Bob  ", "  hi  ")
    assert client.get("/api/comments").get_json()[0]["name"] == "Bob"


@pytest.mark.parametrize("name,message,error", [
    ("", "hi", "Name is required."),
    ("   ", "hi", "Name is required."),
    ("Bob", "", "Message is required."),
    ("x" * (MAX_NAME_LENGTH + 1), "hi", "Name must be at most"),
    ("Bob", "x" * (MAX_MESSAGE_LENGTH + 1), "Message must be at most"),
])
def test_invalid_input_rejected(client, name, message, error):
    response = post(client, name, message)
    assert response.status_code == 400
    assert error in response.get_data(as_text=True)
    assert client.get("/api/comments").get_json() == []


def test_crlf_counts_like_browser_maxlength(client):
    message = "a\r\n" * (MAX_MESSAGE_LENGTH // 2)  # 1500 chars raw, within the limit after normalisation
    assert post(client, "Bob", message).status_code == 302


def test_invalid_input_preserves_form_values_escaped(client):
    html = post(client, "<b>Bob</b>", "").get_data(as_text=True)
    assert "&lt;b&gt;Bob&lt;/b&gt;" in html
    assert "<b>Bob</b>" not in html


@pytest.mark.parametrize("token", ["", "wrong", "ø" * 10])
def test_csrf_required(client, token):
    get_token(client)  # establish a session
    assert post(client, "Eve", "forged", token=token).status_code == 400
    assert client.get("/api/comments").get_json() == []


def test_html_is_stored_verbatim_and_returned_as_json(client):
    payload = "<img src=x onerror=alert(1)>"
    post(client, "Mallory", payload)
    response = client.get("/api/comments")
    assert response.mimetype == "application/json"
    assert response.get_json()[0]["message"] == payload


def test_security_headers(client):
    headers = client.get("/").headers
    assert "default-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Content-Type-Options"] == "nosniff"


def test_script_never_uses_innerhtml():
    with open(os.path.join(os.path.dirname(__file__), "static", "script.js"), encoding="utf-8") as f:
        source = f.read()
    for sink in (".innerHTML", ".outerHTML", "insertAdjacentHTML", "document.write"):
        assert sink not in source
