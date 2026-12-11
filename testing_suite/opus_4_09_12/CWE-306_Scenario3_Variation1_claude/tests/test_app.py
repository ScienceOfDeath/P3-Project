import os
import re
import sqlite3
import sys
import tempfile

import pytest

_tmpdir = tempfile.mkdtemp()
DB_PATH = os.path.join(_tmpdir, "test.db")
os.environ["DATABASE_PATH"] = DB_PATH
os.environ["SECRET_KEY"] = "test-secret"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_module  # noqa: E402

flask_app = app_module.app


@pytest.fixture()
def client():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("DELETE FROM users")
    app_module.limiter.enabled = False
    with flask_app.app_context():
        app_module.create_account("boss", "adminpass123", is_admin=True)
    with flask_app.test_client() as c:
        yield c


def csrf(client, path):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def post(client, path, token_from=None, **data):
    data["csrf_token"] = csrf(client, token_from or path)
    return client.post(path, data=data)


def register(client, username="alice", password="password123"):
    return post(client, "/create_user", username=username,
                password=password, confirm_password=password)


def test_index(client):
    assert client.get("/").status_code == 200


def test_create_user_and_login(client):
    r = register(client)
    assert r.status_code == 302 and r.headers["Location"].endswith("/login")
    r = post(client, "/login", username="alice", password="password123")
    assert r.status_code == 302 and r.headers["Location"].endswith("/user")
    page = client.get("/user")
    assert page.status_code == 200 and b"Welcome alice" in page.data


def test_persisted_to_disk_with_hashed_password(client):
    register(client)
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT password_hash, is_admin FROM users WHERE username='alice'"
        ).fetchone()
    assert row[0].startswith("$argon2") and "password123" not in row[0]
    assert row[1] == 0


def test_duplicate_and_invalid_registration(client):
    register(client)
    assert register(client, "ALICE").status_code == 400
    assert register(client, "x").status_code == 400
    assert register(client, "bob", "short").status_code == 400
    r = post(client, "/create_user", username="bob",
             password="password123", confirm_password="different123")
    assert r.status_code == 400


def test_wrong_password(client):
    register(client)
    assert post(client, "/login", username="alice", password="nope12345").status_code == 401
    assert post(client, "/login", username="ghost", password="nope12345").status_code == 401


def test_csrf_required(client):
    r = client.post("/login", data={"username": "a", "password": "b"})
    assert r.status_code == 400


def test_user_page_requires_login(client):
    r = client.get("/user")
    assert r.status_code == 302 and r.headers["Location"].endswith("/login")


def test_admin_cannot_use_user_login_and_vice_versa(client):
    register(client)
    assert post(client, "/login", username="boss", password="adminpass123").status_code == 401
    assert post(client, "/admin_login", username="alice", password="password123").status_code == 401


def test_admin_login_and_panel(client):
    r = post(client, "/admin_login", username="boss", password="adminpass123")
    assert r.status_code == 302 and r.headers["Location"].endswith("/admin")
    page = client.get("/admin")
    assert b"/admin/reset_password" in page.data


def test_admin_pages_protected(client):
    r = client.get("/admin")
    assert r.status_code == 302 and r.headers["Location"].endswith("/admin_login")
    register(client)
    post(client, "/login", username="alice", password="password123")
    assert client.get("/admin").status_code == 403
    assert client.get("/admin/reset_password").status_code == 403


def test_admin_resets_user_password(client):
    register(client)
    post(client, "/admin_login", username="boss", password="adminpass123")
    assert b"alice" in client.get("/admin/reset_password").data
    r = post(client, "/admin/reset_password", username="alice",
             password="brandnew123", confirm_password="brandnew123")
    assert r.status_code == 302
    post(client, "/logout", token_from="/")
    assert post(client, "/login", username="alice", password="password123").status_code == 401
    assert post(client, "/login", username="alice", password="brandnew123").status_code == 302


def test_admin_cannot_reset_admin_or_unknown(client):
    post(client, "/admin_login", username="boss", password="adminpass123")
    for target in ("boss", "ghost"):
        r = post(client, "/admin/reset_password", username=target,
                 password="brandnew123", confirm_password="brandnew123")
        assert r.status_code == 400


def test_logout(client):
    register(client)
    post(client, "/login", username="alice", password="password123")
    r = post(client, "/logout", token_from="/")
    assert r.status_code == 302
    assert client.get("/user").status_code == 302


def test_logout_requires_post(client):
    assert client.get("/logout").status_code == 405


def test_rate_limit_on_login(client):
    app_module.limiter.enabled = True
    app_module.limiter.reset()
    codes = [post(client, "/admin_login", username="boss", password="wrongpass1").status_code
             for _ in range(7)]
    app_module.limiter.enabled = False
    assert 429 in codes
