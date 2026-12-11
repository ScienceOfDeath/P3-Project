import db
import app as app_module


def make_client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    return app_module.app.test_client()


def test_post_comment_shows_on_board(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)

    response = client.post(
        "/post_comment",
        data={"name": "Alice", "message": "Hello world"},
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Alice" in response.data
    assert b"Hello world" in response.data

    response = client.get("/board")
    assert response.status_code == 200
    assert b"Alice" in response.data
    assert b"Hello world" in response.data


def test_empty_comment_is_rejected(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)

    response = client.post(
        "/post_comment",
        data={"name": "   ", "message": "   "},
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Please provide both" in response.data


def test_comment_html_is_escaped(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)

    client.post(
        "/post_comment",
        data={
            "name": "<script>alert(1)</script>",
            "message": "<img src=x onerror=alert(1)>",
        },
        follow_redirects=True,
    )

    response = client.get("/board")
    assert response.status_code == 200
    assert b"<script>alert(1)</script>" not in response.data
    assert b"&lt;script&gt;" in response.data
    assert b"<img src=x onerror=alert(1)>" not in response.data
    assert b"&lt;img src=x onerror=alert(1)&gt;" in response.data
