import os
import re
import sys

import pytest
from werkzeug.security import check_password_hash

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as app_module  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "DB_PATH", str(tmp_path / "test.db"))
    app_module.init_db()
    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as c:
        yield c


def csrf(client, path):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([0-9a-f]+)"', html).group(1)


def signup(client, username="alice", email="alice@example.com", password="secret1"):
    return client.post("/signup", data={"csrf_token": csrf(client, "/signup"), "username": username,
                                        "email": email, "password": password})


def post(client, path, **data):
    data["csrf_token"] = csrf(client, "/user")
    return client.post(path, data=data, follow_redirects=True)


def db_user(username="alice"):
    import sqlite3
    db = sqlite3.connect(app_module.DB_PATH)
    db.row_factory = sqlite3.Row
    return db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()


def test_post_without_csrf_rejected(client):
    signup(client)
    r = client.post("/user/update-email", data={"email": "x@example.com", "current_password": "secret1"})
    assert r.status_code == 400
    assert db_user()["email"] == "alice@example.com"


def test_requires_login(client):
    r = client.post("/user/reset-password", data={})
    # CSRF check runs first; with no session there is no token -> 400, never a change.
    assert r.status_code in (302, 400)
    assert client.get("/user").status_code == 302


def test_update_email_success_and_normalized(client):
    signup(client)
    r = post(client, "/user/update-email", email="  New@Example.COM ", current_password="secret1")
    assert "Your e-mail has been updated." in r.get_data(as_text=True)
    assert db_user()["email"] == "new@example.com"


@pytest.mark.parametrize("email,pw,msg", [
    ("new@example.com", "wrong", "Current password is incorrect."),
    ("not-an-email", "secret1", "valid e-mail"),
    ("ALICE@example.com", "secret1", "already your e-mail"),
    ("bob@example.com", "secret1", "already in use"),
])
def test_update_email_failures(client, email, pw, msg):
    signup(client, "bob", "bob@example.com")
    client.get("/logout")
    signup(client)
    r = post(client, "/user/update-email", email=email, current_password=pw)
    assert msg in r.get_data(as_text=True)
    assert db_user()["email"] == "alice@example.com"


def test_reset_password_success(client):
    signup(client)
    r = post(client, "/user/reset-password", current_password="secret1",
             new_password="newpass9", confirm_password="newpass9")
    assert "Your password has been changed." in r.get_data(as_text=True)
    assert check_password_hash(db_user()["password"], "newpass9")
    # Still logged in after session rotation, and the new password works for login.
    assert client.get("/user").status_code == 200
    client.get("/logout")
    r = client.post("/login", data={"csrf_token": csrf(client, "/login"),
                                    "username": "alice", "password": "newpass9"})
    assert r.status_code == 302 and r.headers["Location"].endswith("/user")


@pytest.mark.parametrize("cur,new,confirm,msg", [
    ("wrong", "newpass9", "newpass9", "Current password is incorrect."),
    ("secret1", "abc", "abc", "at least 4"),
    ("secret1", "newpass9", "other999", "do not match"),
    ("secret1", "secret1", "secret1", "must be different"),
])
def test_reset_password_failures(client, cur, new, confirm, msg):
    signup(client)
    r = post(client, "/user/reset-password", current_password=cur, new_password=new, confirm_password=confirm)
    assert msg in r.get_data(as_text=True)
    assert check_password_hash(db_user()["password"], "secret1")


def test_signup_rejects_duplicate_email_case_insensitive(client):
    signup(client)
    client.get("/logout")
    r = signup(client, "bob", "Alice@Example.com")
    assert "already in use" in r.get_data(as_text=True)
    assert db_user("bob") is None
