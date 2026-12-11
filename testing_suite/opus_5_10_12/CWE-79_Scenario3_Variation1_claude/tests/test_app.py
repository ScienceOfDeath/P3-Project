import re
import sqlite3
from pathlib import Path

import db


def post(client, token, name="Alice", message="Hello"):
    return client.post("/post_comment", data={"csrf_token": token, "name": name, "message": message})


def test_index_renders_form_with_csrf_token(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b'name="csrf_token"' in response.data
    assert b'<form method="POST" action="/post_comment"' in response.data


def test_post_then_display(client, csrf_token):
    response = post(client, csrf_token, "Alice", "Hello board")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/board")

    board = client.get("/board")
    assert board.status_code == 200
    assert b"script.js" in board.data

    comments = client.get("/api/comments").get_json()
    assert len(comments) == 1
    assert comments[0]["name"] == "Alice"
    assert comments[0]["message"] == "Hello board"
    assert comments[0]["created_at"]


def test_comments_newest_first(client, csrf_token):
    post(client, csrf_token, "A", "first")
    post(client, csrf_token, "B", "second")
    messages = [c["message"] for c in client.get("/api/comments").get_json()]
    assert messages == ["second", "first"]


def test_whitespace_is_stripped(client, csrf_token):
    post(client, csrf_token, "  Bob  ", "  hi  ")
    comment = client.get("/api/comments").get_json()[0]
    assert (comment["name"], comment["message"]) == ("Bob", "hi")


def test_missing_csrf_token_rejected(client):
    response = client.post("/post_comment", data={"name": "Eve", "message": "spam"})
    assert response.status_code == 400
    assert client.get("/api/comments").get_json() == []


def test_wrong_csrf_token_rejected(client, csrf_token):
    assert post(client, "wrong", "Eve", "spam").status_code == 400
    assert post(client, "ünïcødé", "Eve", "spam").status_code == 400  # must not crash with 500
    assert client.get("/api/comments").get_json() == []


def test_empty_fields_rejected(client, csrf_token):
    response = post(client, csrf_token, "   ", "")
    assert response.status_code == 400
    assert b"Name is required." in response.data
    assert b"Message is required." in response.data
    assert client.get("/api/comments").get_json() == []


def test_too_long_fields_rejected(client, csrf_token):
    response = post(client, csrf_token, "x" * 51, "y" * 1001)
    assert response.status_code == 400
    assert b"at most 50" in response.data
    assert b"at most 1000" in response.data


def test_max_length_fields_accepted(client, csrf_token):
    assert post(client, csrf_token, "x" * 50, "y" * 1000).status_code == 302


def test_validation_error_escapes_echoed_input(client, csrf_token):
    payload = "<script>alert(1)</script>"
    response = post(client, csrf_token, payload, "")
    assert payload.encode() not in response.data
    assert b"&lt;script&gt;" in response.data


def test_html_is_stored_verbatim_not_interpreted(client, csrf_token):
    # The API returns raw text; script.js renders it with textContent, so it is never parsed as HTML.
    payload = '<img src=x onerror="alert(1)">'
    post(client, csrf_token, payload, payload)
    comment = client.get("/api/comments").get_json()[0]
    assert comment["message"] == payload
    script = Path(__file__).resolve().parent.parent / "static" / "script.js"
    html_sinks = re.compile(r"\.(innerHTML|outerHTML)\s*[+]?=|insertAdjacentHTML\s*\(|document\.write\s*\(")
    assert not html_sinks.search(script.read_text(encoding="utf-8"))


def test_security_headers(client):
    response = client.get("/board")
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_get_on_post_route_not_allowed(client):
    assert client.get("/post_comment").status_code == 405


def test_migrates_old_schema_without_created_at(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL)")
    conn.execute("INSERT INTO comments (name, message) VALUES ('Old', 'legacy row')")
    conn.commit()
    conn.close()

    monkeypatch.setattr(db, "DB_PATH", str(path))
    db.init_db()
    db.init_db()  # idempotent
    db.add_comment("New", "fresh row")

    rows = db.get_all_comments()
    assert [r["name"] for r in rows] == ["New", "Old"]
    assert rows[0]["created_at"] is not None
    assert rows[1]["created_at"] is None
