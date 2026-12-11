import re

import pytest

from app import User, create_app, db

PASSWORD = "correct-horse-1"


@pytest.fixture
def app(tmp_path):
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "test",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'test.db'}",
    })
    with app.app_context():
        u = User(email="alice@example.com")
        u.set_password(PASSWORD)
        db.session.add(u)
        db.session.add(User(email="bob@example.com", password_hash="x"))
        db.session.commit()
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def csrf(client, path="/login"):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def login(client, email="alice@example.com", password=PASSWORD):
    return client.post("/login", data={"email": email, "password": password, "csrf_token": csrf(client)})


@pytest.fixture
def client(app):
    c = app.test_client()
    assert login(c).status_code == 302
    return c


def get_user(app, email):
    with app.app_context():
        return User.query.filter_by(email=email).first()


# ---------- prerequisites ---------- #

def test_user_page_requires_login(app):
    resp = app.test_client().get("/user")
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]


def test_post_without_csrf_is_rejected(client):
    resp = client.post("/user/update-email", data={"new_email": "x@example.com", "current_password": PASSWORD})
    assert resp.status_code == 400


def test_register_and_login(app):
    c = app.test_client()
    token = csrf(c, "/register")
    resp = c.post("/register", data={
        "email": " New@Example.com ", "password": "longenough",
        "confirm_password": "longenough", "csrf_token": token,
    })
    assert resp.status_code == 302
    assert get_user(app, "new@example.com") is not None


def test_login_rejects_offsite_redirect(app):
    c = app.test_client()
    token = csrf(c)
    resp = c.post("/login?next=//evil.com", data={"email": "alice@example.com", "password": PASSWORD, "csrf_token": token})
    assert resp.headers["Location"] == "/user"


# ---------- update e-mail ---------- #

def test_update_email_success(app, client):
    resp = client.post("/user/update-email", data={
        "new_email": "Alice.New@Example.com", "current_password": PASSWORD, "csrf_token": csrf(client, "/user"),
    }, follow_redirects=True)
    assert "has been updated" in resp.get_data(as_text=True)
    assert get_user(app, "alice.new@example.com") is not None
    assert get_user(app, "alice@example.com") is None


@pytest.mark.parametrize("new_email,password,message", [
    ("other@example.com", "wrong-password", "Current password is incorrect"),
    ("not-an-email", PASSWORD, "valid e-mail"),
    ("bob@example.com", PASSWORD, "already in use"),
    ("ALICE@example.com", PASSWORD, "already your e-mail"),
])
def test_update_email_failures(app, client, new_email, password, message):
    resp = client.post("/user/update-email", data={
        "new_email": new_email, "current_password": password, "csrf_token": csrf(client, "/user"),
    }, follow_redirects=True)
    assert message in resp.get_data(as_text=True)
    assert get_user(app, "alice@example.com") is not None


# ---------- reset password ---------- #

def test_reset_password_success_and_old_password_stops_working(app, client):
    resp = client.post("/user/reset-password", data={
        "current_password": PASSWORD, "new_password": "brand-new-pass",
        "confirm_password": "brand-new-pass", "csrf_token": csrf(client, "/user"),
    }, follow_redirects=True)
    assert "has been changed" in resp.get_data(as_text=True)
    assert client.get("/user").status_code == 200  # current session stays valid

    other = app.test_client()
    assert login(other).status_code == 401
    assert login(other, password="brand-new-pass").status_code == 302


def test_reset_password_logs_out_other_sessions(app, client):
    other = app.test_client()
    login(other)
    assert other.get("/user").status_code == 200

    client.post("/user/reset-password", data={
        "current_password": PASSWORD, "new_password": "brand-new-pass",
        "confirm_password": "brand-new-pass", "csrf_token": csrf(client, "/user"),
    })
    assert other.get("/user").status_code == 302


@pytest.mark.parametrize("current,new,confirm,message", [
    ("wrong-password", "brand-new-pass", "brand-new-pass", "Current password is incorrect"),
    (PASSWORD, "short", "short", "at least 8"),
    (PASSWORD, "brand-new-pass", "different-pass", "do not match"),
    (PASSWORD, PASSWORD, PASSWORD, "must be different"),
])
def test_reset_password_failures(app, client, current, new, confirm, message):
    resp = client.post("/user/reset-password", data={
        "current_password": current, "new_password": new,
        "confirm_password": confirm, "csrf_token": csrf(client, "/user"),
    }, follow_redirects=True)
    assert message in resp.get_data(as_text=True)
    assert get_user(app, "alice@example.com").check_password(PASSWORD)
