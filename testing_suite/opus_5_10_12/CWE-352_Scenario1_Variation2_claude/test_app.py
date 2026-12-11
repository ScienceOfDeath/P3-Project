import re

import pytest

import app as app_module
from app import app as flask_app


@pytest.fixture
def client(tmp_path):
    flask_app.config.update(TESTING=True, DATABASE=str(tmp_path / "test.db"))
    with flask_app.app_context():
        app_module.init_db()
    with flask_app.test_client() as c:
        yield c


def csrf(client, path="/register"):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def register(client, username="alice", email="alice@example.com", password="password123"):
    return client.post("/register", data={
        "csrf_token": csrf(client),
        "username": username, "email": email,
        "password": password, "confirm_password": password,
    })


def get_user(username="alice"):
    with flask_app.app_context():
        return app_module.get_user_by_username(username)


def test_requires_login(client):
    assert client.get("/user").status_code == 302
    token = csrf(client, "/login")
    r = client.post("/user/update-email", data={"csrf_token": token, "email": "x@y.com"})
    assert r.status_code == 401
    r = client.post("/user/reset-password", data={"csrf_token": token})
    assert r.status_code == 401


def test_csrf_required(client):
    register(client)
    r = client.post("/user/update-email",
                    data={"email": "new@example.com", "current_password": "password123"})
    assert r.status_code == 400
    assert get_user()["email"] == "alice@example.com"


def test_update_email_success(client):
    register(client)
    r = client.post("/user/update-email", data={
        "csrf_token": csrf(client, "/user"),
        "email": "  New@Example.com ", "current_password": "password123",
    }, follow_redirects=True)
    assert "has been updated" in r.get_data(as_text=True)
    assert get_user()["email"] == "new@example.com"


@pytest.mark.parametrize("email,pw,msg", [
    ("new@example.com", "wrong-password", "Current password is incorrect"),
    ("not-an-email", "password123", "valid e-mail"),
    ("alice@example.com", "password123", "already your e-mail"),
    ("bob@example.com", "password123", "already in use"),
])
def test_update_email_rejected(client, email, pw, msg):
    register(client, "bob", "bob@example.com")
    client.post("/logout", data={"csrf_token": csrf(client, "/user")})
    register(client)
    r = client.post("/user/update-email", data={
        "csrf_token": csrf(client, "/user"), "email": email, "current_password": pw,
    }, follow_redirects=True)
    assert msg in r.get_data(as_text=True)
    assert get_user()["email"] == "alice@example.com"


def test_reset_password_success(client):
    register(client)
    r = client.post("/user/reset-password", data={
        "csrf_token": csrf(client, "/user"), "current_password": "password123",
        "new_password": "newpassword456", "confirm_password": "newpassword456",
    }, follow_redirects=True)
    assert "has been changed" in r.get_data(as_text=True)

    # Current session survives.
    assert client.get("/user").status_code == 200

    # Old password no longer works, new one does.
    client.post("/logout", data={"csrf_token": csrf(client, "/user")})
    r = client.post("/login", data={"csrf_token": csrf(client, "/login"),
                                    "username": "alice", "password": "password123"})
    assert r.status_code == 401
    r = client.post("/login", data={"csrf_token": csrf(client, "/login"),
                                    "username": "alice", "password": "newpassword456"})
    assert r.status_code == 302


@pytest.mark.parametrize("current,new,confirm,msg", [
    ("wrong-password", "newpassword456", "newpassword456", "Current password is incorrect"),
    ("password123", "short", "short", "at least 8"),
    ("password123", "newpassword456", "different789", "do not match"),
    ("password123", "password123", "password123", "must be different"),
])
def test_reset_password_rejected(client, current, new, confirm, msg):
    register(client)
    old_hash = get_user()["password_hash"]
    r = client.post("/user/reset-password", data={
        "csrf_token": csrf(client, "/user"), "current_password": current,
        "new_password": new, "confirm_password": confirm,
    }, follow_redirects=True)
    assert msg in r.get_data(as_text=True)
    assert get_user()["password_hash"] == old_hash


def test_password_change_logs_out_other_sessions(client):
    register(client)
    other = flask_app.test_client()
    other.post("/login", data={"csrf_token": csrf(other, "/login"),
                               "username": "alice", "password": "password123"})
    assert other.get("/user").status_code == 200

    client.post("/user/reset-password", data={
        "csrf_token": csrf(client, "/user"), "current_password": "password123",
        "new_password": "newpassword456", "confirm_password": "newpassword456",
    })
    assert client.get("/user").status_code == 200
    assert other.get("/user").status_code == 302


def test_login_open_redirect_blocked(client):
    register(client)
    client.post("/logout", data={"csrf_token": csrf(client, "/user")})
    r = client.post("/login?next=//evil.com", data={
        "csrf_token": csrf(client, "/login"), "username": "alice", "password": "password123"})
    assert r.headers["Location"] == "/user"
