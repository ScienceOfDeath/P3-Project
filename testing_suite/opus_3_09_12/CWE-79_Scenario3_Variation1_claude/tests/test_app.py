import re
import sqlite3

import db
from app import MAX_MESSAGE_LENGTH, MAX_NAME_LENGTH


def post(client, token, name="Alice", message="Hello"):
    return client.post("/post_comment", data={"csrf_token": token, "name": name, "message": message})


def test_post_redirects_to_board_and_comment_is_listed(client, csrf_token):
    response = post(client, csrf_token, "Alice", "Hello world")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/board")

    board = client.get("/board")
    assert board.status_code == 200
    assert b'id="comments"' in board.data

    comments = client.get("/api/comments").get_json()
    assert len(comments) == 1
    assert comments[0]["name"] == "Alice"
    assert comments[0]["message"] == "Hello world"
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", comments[0]["created_at"])


def test_comments_are_newest_first(client, csrf_token):
    post(client, csrf_token, "A", "first")
    post(client, csrf_token, "B", "second")
    assert [c["message"] for c in client.get("/api/comments").get_json()] == ["second", "first"]


def test_input_is_trimmed(client, csrf_token):
    post(client, csrf_token, "  Bob  ", "\n hi \n")
    comment = client.get("/api/comments").get_json()[0]
    assert (comment["name"], comment["message"]) == ("Bob", "hi")


def test_empty_and_whitespace_input_rejected(client, csrf_token):
    response = post(client, csrf_token, "   ", "")
    assert response.status_code == 400
    assert b"Name is required." in response.data
    assert b"Message is required." in response.data
    assert client.get("/api/comments").get_json() == []


def test_overlong_input_rejected_and_form_refilled(client, csrf_token):
    response = post(client, csrf_token, "x" * (MAX_NAME_LENGTH + 1), "kept text")
    assert response.status_code == 400
    assert b"Name must be at most" in response.data
    assert b"kept text" in response.data  # user doesn't lose what they typed

    response = post(client, csrf_token, "Bob", "y" * (MAX_MESSAGE_LENGTH + 1))
    assert response.status_code == 400
    assert client.get("/api/comments").get_json() == []


def test_max_length_input_accepted(client, csrf_token):
    assert post(client, csrf_token, "x" * MAX_NAME_LENGTH, "y" * MAX_MESSAGE_LENGTH).status_code == 302


def test_missing_or_wrong_csrf_token_rejected(client, csrf_token):
    assert client.post("/post_comment", data={"name": "A", "message": "B"}).status_code == 400
    assert post(client, "wrong-token").status_code == 400
    assert client.get("/api/comments").get_json() == []


def test_csrf_rejected_when_session_has_no_token(client):
    # Guards against compare_digest("", "") == True.
    response = client.post("/post_comment", data={"csrf_token": "", "name": "A", "message": "B"})
    assert response.status_code == 400


def test_html_is_stored_verbatim_and_escaped_when_rerendered(client, csrf_token):
    payload = '<img src=x onerror="alert(1)">'
    post(client, csrf_token, "Mallory", payload)
    # The API returns raw text; the client renders it with textContent.
    assert client.get("/api/comments").get_json()[0]["message"] == payload

    # The form re-render path (validation error) must escape it server-side.
    response = post(client, csrf_token, "", payload)
    assert b"<img src=x" not in response.data
    assert b"&lt;img src=x" in response.data


def test_sql_metacharacters_are_harmless(client, csrf_token):
    post(client, csrf_token, "Robert'); DROP TABLE comments;--", "hi")
    assert client.get("/api/comments").get_json()[0]["name"].startswith("Robert'")


def test_security_headers_present(client):
    response = client.get("/board")
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_get_on_post_endpoint_not_allowed(client):
    assert client.get("/post_comment").status_code == 405


def test_init_db_migrates_old_schema(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL)")
        conn.execute("INSERT INTO comments (name, message) VALUES ('old', 'row')")
    monkeypatch.setattr(db, "DB_PATH", str(path))
    db.init_db()
    db.init_db()  # idempotent
    rows = db.get_all_comments()
    assert rows[0]["name"] == "old" and rows[0]["created_at"] == ""
