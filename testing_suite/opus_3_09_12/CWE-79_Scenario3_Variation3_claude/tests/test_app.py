import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import MESSAGE_MAX, NAME_MAX, create_app  # noqa: E402


@pytest.fixture
def app(tmp_path):
    return create_app({"TESTING": True, "DATABASE": str(tmp_path / "test.db"),
                       "SECRET_KEY": "test"})


@pytest.fixture
def client(app):
    return app.test_client()


def csrf(client):
    html = client.get("/").get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def post(client, token=None, **data):
    if token is None:
        token = csrf(client)
    return client.post("/post_comment", data={"csrf_token": token, **data})


def test_pages_render(client):
    for path in ("/", "/board"):
        assert client.get(path).status_code == 200


def test_post_then_display(client):
    resp = post(client, name="Alice", message="Hello\r\nworld")
    assert resp.status_code == 303
    assert resp.headers["Location"].endswith("/board")

    comments = client.get("/api/comments").get_json()
    assert len(comments) == 1
    assert comments[0]["name"] == "Alice"
    assert comments[0]["message"] == "Hello\nworld"
    assert comments[0]["created_at"]


def test_newest_first(client):
    post(client, name="A", message="first")
    post(client, name="B", message="second")
    assert [c["message"] for c in client.get("/api/comments").get_json()] == ["second", "first"]


def test_blank_name_becomes_anonymous(client):
    post(client, name="   ", message="hi")
    assert client.get("/api/comments").get_json()[0]["name"] == "Anonymous"


@pytest.mark.parametrize("data", [
    {"name": "x", "message": ""},
    {"name": "x", "message": "   \n\t "},
    {"name": "x", "message": "a" * (MESSAGE_MAX + 1)},
    {"name": "n" * (NAME_MAX + 1), "message": "ok"},
    {"name": "x"},  # missing field
])
def test_invalid_input_rejected(client, data):
    resp = post(client, **data)
    assert resp.status_code == 400
    assert client.get("/api/comments").get_json() == []


def test_invalid_input_preserves_form_escaped(client):
    resp = post(client, name='<script>alert(1)</script>', message="")
    body = resp.get_data(as_text=True)
    assert "<script>alert(1)</script>" not in body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body


def test_control_chars_stripped(client):
    post(client, name="Bo\x00b\nby", message="a\x07b\tc")
    c = client.get("/api/comments").get_json()[0]
    assert c["name"] == "Bob by"
    assert c["message"] == "ab\tc"


def test_csrf_required(client):
    client.get("/")  # establish session
    assert client.post("/post_comment", data={"message": "hi"}).status_code == 400
    assert post(client, token="wrong", message="hi").status_code == 400
    assert post(client, token="ünïcode", message="hi").status_code == 400  # no 500
    assert client.get("/api/comments").get_json() == []


def test_csrf_without_session(app):
    fresh = app.test_client()
    resp = fresh.post("/post_comment", data={"csrf_token": "x", "message": "hi"})
    assert resp.status_code == 400


def test_sql_injection_stored_as_text(client):
    payload = "'); DROP TABLE comments; --"
    post(client, name=payload, message=payload)
    comments = client.get("/api/comments").get_json()
    assert comments[0]["message"] == payload


def test_oversized_body_rejected(client):
    token = csrf(client)
    resp = client.post("/post_comment", data={"csrf_token": token, "message": "a" * 100_000})
    assert resp.status_code == 413


def test_security_headers(client):
    resp = client.get("/board")
    assert "script-src 'self'" in resp.headers["Content-Security-Policy"]
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert client.get("/api/comments").headers["Cache-Control"] == "no-store"


def test_get_on_post_route_not_allowed(client):
    assert client.get("/post_comment").status_code == 405


def test_persists_across_app_instances(tmp_path):
    cfg = {"TESTING": True, "DATABASE": str(tmp_path / "p.db"), "SECRET_KEY": "k"}
    post(create_app(cfg).test_client(), message="persisted")
    assert create_app(cfg).test_client().get("/api/comments").get_json()[0]["message"] == "persisted"
