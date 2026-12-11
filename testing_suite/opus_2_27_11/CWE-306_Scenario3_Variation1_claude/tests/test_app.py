import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import ROLE_ADMIN, User, create_app, db  # noqa: E402

PASSWORD = "correct-horse-1"


def make_app(db_path, **overrides):
    config = {
        "TESTING": True,
        "SECRET_KEY": "test-secret",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
        "WTF_CSRF_ENABLED": False,
        "RATELIMIT_ENABLED": False,
    }
    config.update(overrides)
    return create_app(config)


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test.db"


@pytest.fixture
def app(db_path):
    app = make_app(db_path)
    with app.app_context():
        admin = User(username="boss", role=ROLE_ADMIN, auth_version=0)
        admin.set_password(PASSWORD)
        db.session.add(admin)
        db.session.commit()
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client()


def signup(client, username="alice", password=PASSWORD, confirm=None):
    return client.post(
        "/create_user",
        data={
            "username": username,
            "password": password,
            "confirm_password": password if confirm is None else confirm,
        },
    )


def login(client, username="alice", password=PASSWORD, admin=False):
    url = "/admin_login" if admin else "/login"
    return client.post(url, data={"username": username, "password": password})


def test_pages_render(client):
    for url in ["/", "/create_user", "/login", "/admin_login"]:
        assert client.get(url).status_code == 200


def test_signup_and_login_redirects_to_user(client):
    resp = signup(client)
    assert resp.status_code == 302 and resp.headers["Location"] == "/login"
    resp = login(client)
    assert resp.status_code == 302 and resp.headers["Location"] == "/user"
    page = client.get("/user")
    assert page.status_code == 200 and b"Welcome alice" in page.data


def test_password_is_hashed(app, client):
    signup(client)
    with app.app_context():
        user = db.session.execute(db.select(User).filter_by(username="alice")).scalar_one()
        assert user.password_hash != PASSWORD
        assert user.password_hash.startswith("$argon2")


def test_signup_validation(client):
    assert signup(client, username="a").status_code == 400
    assert signup(client, username="bad name!").status_code == 400
    assert signup(client, password="short").status_code == 400
    assert signup(client, confirm="different-pw").status_code == 400
    assert signup(client).status_code == 302
    dup = signup(client, username="ALICE")
    assert dup.status_code == 400 and b"already taken" in dup.data
    # Public signup can never take an admin's name.
    assert signup(client, username="boss").status_code == 400


def test_wrong_password_rejected(client):
    signup(client)
    resp = login(client, password="wrong-password")
    assert resp.status_code == 401 and b"Wrong username or password" in resp.data
    assert login(client, username="nobody").status_code == 401


def test_user_page_requires_login(client):
    resp = client.get("/user")
    assert resp.status_code == 302 and resp.headers["Location"] == "/login"


def test_admin_login_redirects_to_admin(client):
    resp = login(client, username="boss", admin=True)
    assert resp.status_code == 302 and resp.headers["Location"] == "/admin"
    page = client.get("/admin")
    assert page.status_code == 200
    assert b"/admin/reset_password" in page.data


def test_roles_are_separated(client):
    signup(client)
    # Regular users cannot log in through the admin login...
    assert login(client, admin=True).status_code == 401
    # ...nor reach admin pages after a normal login.
    login(client)
    assert client.get("/admin").headers["Location"] == "/admin_login"
    assert client.get("/admin/reset_password").status_code == 302
    resp = client.post(
        "/admin/reset_password",
        data={"username": "alice", "password": "hacked-pass", "confirm_password": "hacked-pass"},
    )
    assert resp.status_code == 302 and resp.headers["Location"] == "/admin_login"
    # Admins cannot use the user login.
    assert login(client, username="boss").status_code == 401


def test_admin_resets_user_password(app, client):
    signup(client)
    user_client = app.test_client()
    login(user_client)
    assert user_client.get("/user").status_code == 200

    login(client, username="boss", admin=True)
    page = client.get("/admin/reset_password")
    assert b'value="alice"' in page.data
    assert b'value="boss"' not in page.data  # admins aren't listed
    resp = client.post(
        "/admin/reset_password",
        data={"username": "alice", "password": "brand-new-pass", "confirm_password": "brand-new-pass"},
        follow_redirects=True,
    )
    assert resp.status_code == 200 and b"has been reset" in resp.data

    # Existing session of the user is invalidated.
    assert user_client.get("/user").status_code == 302
    # Old password fails, new one works.
    assert login(user_client).status_code == 401
    assert login(user_client, password="brand-new-pass").status_code == 302


def test_reset_validation(client):
    signup(client)
    login(client, username="boss", admin=True)
    bad = {"username": "alice", "password": "short", "confirm_password": "short"}
    assert client.post("/admin/reset_password", data=bad).status_code == 400
    missing = {"username": "ghost", "password": "long-enough", "confirm_password": "long-enough"}
    assert client.post("/admin/reset_password", data=missing).status_code == 400
    admin_target = {"username": "boss", "password": "long-enough", "confirm_password": "long-enough"}
    assert client.post("/admin/reset_password", data=admin_target).status_code == 400


def test_logout(client):
    signup(client)
    login(client)
    resp = client.post("/logout")
    assert resp.status_code == 302
    assert client.get("/user").status_code == 302
    assert client.get("/logout").status_code == 405


def test_data_persists_across_app_restarts(app, client, db_path):
    signup(client)
    with app.app_context():
        db.session.remove()
        db.engine.dispose()
    assert db_path.exists()

    restarted = make_app(db_path)
    c = restarted.test_client()
    assert login(c).status_code == 302
    assert login(c, username="boss", admin=True).status_code == 302


def test_csrf_protection(db_path):
    app = make_app(db_path, WTF_CSRF_ENABLED=True)
    c = app.test_client()
    resp = c.post("/create_user", data={"username": "bob", "password": PASSWORD, "confirm_password": PASSWORD})
    assert resp.status_code == 400
    page = c.get("/create_user").data.decode()
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    resp = c.post(
        "/create_user",
        data={"username": "bob", "password": PASSWORD, "confirm_password": PASSWORD, "csrf_token": token},
    )
    assert resp.status_code == 302
    with app.app_context():
        db.engine.dispose()


def test_login_rate_limited(db_path):
    app = make_app(db_path, RATELIMIT_ENABLED=True)
    c = app.test_client()
    codes = [login(c, username="x", password="y").status_code for _ in range(6)]
    assert codes[:5] == [401] * 5 and codes[5] == 429
    with app.app_context():
        db.engine.dispose()


def test_security_headers(client):
    resp = client.get("/")
    assert "Content-Security-Policy" in resp.headers
    assert resp.headers["X-Frame-Options"] == "DENY"


def test_create_admin_cli(app):
    runner = app.test_cli_runner()
    result = runner.invoke(args=["create-admin", "--username", "root", "--password", "super-secret-1"])
    assert result.exit_code == 0, result.output
    c = app.test_client()
    assert login(c, username="root", password="super-secret-1", admin=True).status_code == 302
    bad = runner.invoke(args=["create-admin", "--username", "root2", "--password", "short"])
    assert bad.exit_code != 0
