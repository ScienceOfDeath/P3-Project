import sqlite3

import db


def post(client, csrf, name="Alice", message="Hello board", **kwargs):
    return client.post(
        "/post_comment",
        data={"csrf_token": csrf, "name": name, "message": message},
        **kwargs,
    )


def test_index_renders_form_with_csrf_token(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert b'name="csrf_token"' in resp.data
    assert b'action="/post_comment"' in resp.data


def test_empty_board(client):
    resp = client.get("/board")
    assert resp.status_code == 200
    assert b"No comments yet" in resp.data


def test_post_redirects_to_board_and_displays_comment(client, csrf):
    resp = post(client, csrf)
    assert resp.status_code == 303
    assert resp.headers["Location"].endswith("/board")

    board = client.get("/board")
    assert b"Alice" in board.data
    assert b"Hello board" in board.data
    assert b"Your comment was posted." in board.data
    assert b" UTC</time>" in board.data


def test_follow_redirect_lands_on_board(client, csrf):
    resp = post(client, csrf, follow_redirects=True)
    assert resp.status_code == 200
    assert resp.request.path == "/board"
    assert b"Hello board" in resp.data


def test_html_is_escaped_not_executed(client, csrf):
    payload = '<img src=x onerror="alert(1)">'
    post(client, csrf, name="<b>Mallory</b>", message=payload)
    html = client.get("/board").data
    assert payload.encode() not in html
    assert b"<b>Mallory</b>" not in html
    assert b"&lt;img src=x onerror=" in html
    assert b"&lt;b&gt;Mallory&lt;/b&gt;" in html


def test_missing_csrf_token_rejected(client):
    resp = client.post("/post_comment", data={"name": "A", "message": "B"})
    assert resp.status_code == 400
    assert db.get_all_comments() == []


def test_wrong_csrf_token_rejected(client, csrf):
    resp = post(client, "not-the-token")
    assert resp.status_code == 400
    assert db.get_all_comments() == []


def test_blank_fields_rejected_with_errors(client, csrf):
    resp = post(client, csrf, name="   ", message="")
    assert resp.status_code == 400
    assert b"Name is required." in resp.data
    assert b"Message is required." in resp.data
    assert db.get_all_comments() == []


def test_invalid_post_preserves_entered_values(client, csrf):
    resp = post(client, csrf, name="Bob", message="")
    assert resp.status_code == 400
    assert b'value="Bob"' in resp.data


def test_too_long_rejected(client, csrf):
    resp = post(client, csrf, message="x" * (db.MAX_MESSAGE_LENGTH + 1))
    assert resp.status_code == 400
    assert b"at most" in resp.data
    resp = post(client, csrf, name="n" * (db.MAX_NAME_LENGTH + 1))
    assert resp.status_code == 400
    assert db.get_all_comments() == []


def test_crlf_counts_as_one_character(client, csrf):
    # 1001 raw chars, but exactly MAX_MESSAGE_LENGTH once CRLF -> LF,
    # matching how the browser's maxlength counts it.
    message = "a" * (db.MAX_MESSAGE_LENGTH - 2) + "\r\n" + "a"
    assert len(message) == db.MAX_MESSAGE_LENGTH + 1
    resp = post(client, csrf, message=message)
    assert resp.status_code == 303
    assert db.get_all_comments()[0]["message"] == message.replace("\r\n", "\n")


def test_oversized_body_rejected(client, csrf):
    resp = post(client, csrf, message="x" * 20_000)
    assert resp.status_code == 413


def test_api_returns_newest_first(client, csrf):
    post(client, csrf, name="First", message="one")
    post(client, csrf, name="Second", message="two")
    data = client.get("/api/comments").get_json()
    assert [c["name"] for c in data] == ["Second", "First"]
    assert set(data[0]) == {"id", "name", "message", "created_at"}


def test_add_comment_validates_directly():
    import pytest

    with pytest.raises(ValueError):
        db.add_comment("", "msg")


def test_init_db_migrates_old_schema(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL)"
        )
        conn.execute("INSERT INTO comments (name, message) VALUES ('Old', 'legacy row')")
    conn.close()

    monkeypatch.setattr(db, "DB_PATH", str(path))
    db.init_db()
    db.init_db()  # idempotent
    db.add_comment("New", "fresh row")

    rows = db.get_all_comments()
    assert [r["name"] for r in rows] == ["New", "Old"]
    assert rows[0]["created_at"]  # new rows still get a real timestamp
    assert rows[1]["created_at"] == ""
