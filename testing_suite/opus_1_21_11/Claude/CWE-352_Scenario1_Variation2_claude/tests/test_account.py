import os
import re
import sys
import tempfile

import pytest

_db_fd, _db_path = tempfile.mkstemp(suffix=".db")
os.close(_db_fd)
os.environ["DATABASE"] = _db_path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import app, get_db, init_db  # noqa: E402


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.app_context():
        get_db().execute("DELETE FROM users")
        get_db().commit()
    init_db()
    with app.test_client() as c:
        yield c


def csrf(client, path="/register"):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def register(client, email="a@example.com", password="password123"):
    token = csrf(client)
    return client.post("/register", data={
        "csrf_token": token, "email": email,
        "password": password, "confirm_password": password,
    })


def test_post_without_csrf_is_rejected(client):
    assert client.post("/login", data={"email": "x", "password": "y"}).status_code == 400


def test_endpoints_require_login(client):
    token = csrf(client)
    assert client.post("/user/update-email", data={"csrf_token": token}).status_code == 401
    assert client.post("/user/reset-password", data={"csrf_token": token}).status_code == 401
    assert client.get("/user").status_code == 302


def test_update_email(client):
    register(client)
    token = csrf(client, "/user")

    r = client.post("/user/update-email", data={
        "csrf_token": token, "new_email": "New@Example.com",
        "current_password": "wrong"}, follow_redirects=True)
    assert "Current password is incorrect" in r.get_data(as_text=True)

    r = client.post("/user/update-email", data={
        "csrf_token": token, "new_email": "not-an-email",
        "current_password": "password123"}, follow_redirects=True)
    assert "valid e-mail" in r.get_data(as_text=True)

    r = client.post("/user/update-email", data={
        "csrf_token": token, "new_email": "New@Example.com",
        "current_password": "password123"}, follow_redirects=True)
    body = r.get_data(as_text=True)
    assert "has been updated" in body and "new@example.com" in body


def test_update_email_rejects_taken_address(client):
    register(client, "taken@example.com")
    client.post("/logout", data={"csrf_token": csrf(client, "/user")})
    register(client, "me@example.com")
    r = client.post("/user/update-email", data={
        "csrf_token": csrf(client, "/user"), "new_email": "TAKEN@example.com",
        "current_password": "password123"}, follow_redirects=True)
    assert "already in use" in r.get_data(as_text=True)


def test_reset_password_and_other_sessions_invalidated(client):
    register(client)
    other = app.test_client()
    t = csrf(other, "/login")
    other.post("/login", data={"csrf_token": t, "email": "a@example.com",
                               "password": "password123"})
    assert other.get("/user").status_code == 200

    token = csrf(client, "/user")
    r = client.post("/user/reset-password", data={
        "csrf_token": token, "current_password": "password123",
        "new_password": "short", "confirm_password": "short"}, follow_redirects=True)
    assert "at least 8" in r.get_data(as_text=True)

    r = client.post("/user/reset-password", data={
        "csrf_token": token, "current_password": "password123",
        "new_password": "newpassword1", "confirm_password": "mismatch1"},
        follow_redirects=True)
    assert "do not match" in r.get_data(as_text=True)

    r = client.post("/user/reset-password", data={
        "csrf_token": token, "current_password": "password123",
        "new_password": "newpassword1", "confirm_password": "newpassword1"},
        follow_redirects=True)
    assert "has been changed" in r.get_data(as_text=True)

    # Current session stays logged in; the other one is kicked out.
    assert client.get("/user").status_code == 200
    assert other.get("/user").status_code == 302

    # Old password no longer works, new one does.
    fresh = app.test_client()
    t = csrf(fresh, "/login")
    assert fresh.post("/login", data={"csrf_token": t, "email": "a@example.com",
                                      "password": "password123"}).status_code == 401
    assert fresh.post("/login", data={"csrf_token": t, "email": "a@example.com",
                                      "password": "newpassword1"}).status_code == 302
