import os
import re
import subprocess
import sys
import tempfile

import pytest

# Point the app at a throwaway database BEFORE importing it.
_TMP = tempfile.mkdtemp()
_DB_PATH = os.path.join(_TMP, "test.db").replace("\\", "/")
os.environ["DATABASE_URL"] = f"sqlite:///{_DB_PATH}"
os.environ["SECRET_KEY"] = "test-secret"
os.environ.pop("ADMIN_USERNAME", None)
os.environ.pop("ADMIN_PASSWORD", None)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as app_module  # noqa: E402
from app import User, app, create_account, db, limiter  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def clean_db():
    app.config["TESTING"] = True
    limiter.enabled = False
    with app.app_context():
        db.drop_all()
        db.create_all()
        create_account("boss", "adminpass123", is_admin=True)
    yield


@pytest.fixture
def client():
    return app.test_client()


def csrf(client, path):
    html = client.get(path).get_data(as_text=True)
    m = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert m, f"no csrf token on {path}"
    return m.group(1)


def post(client, path, data, follow=False):
    data = dict(data, csrf_token=csrf(client, path))
    return client.post(path, data=data, follow_redirects=follow)


def signup(client, username="alice", password="password123", confirm=None):
    return post(client, "/create_user", {
        "username": username, "password": password,
        "confirm_password": confirm if confirm is not None else password,
    })


def test_pages_render(client):
    for path in ["/", "/create_user", "/login", "/admin_login"]:
        assert client.get(path).status_code == 200


def test_create_user_and_login(client):
    r = signup(client)
    assert r.status_code == 302 and r.headers["Location"].endswith("/login")
    with app.app_context():
        u = User.query.filter_by(username="alice").one()
        assert not u.is_admin
        assert u.password_hash.startswith("$argon2")
    r = post(client, "/login", {"username": "alice", "password": "password123"})
    assert r.status_code == 302 and r.headers["Location"].endswith("/user")
    page = client.get("/user").get_data(as_text=True)
    assert "Welcome alice" in page


def test_signup_validation(client):
    assert signup(client, username="a").status_code == 400
    assert signup(client, password="short").status_code == 400
    assert signup(client, confirm="different123").status_code == 400
    signup(client)
    r = signup(client, username="ALICE")
    assert r.status_code == 400 and "already taken" in r.get_data(as_text=True)


def test_wrong_password(client):
    signup(client)
    r = post(client, "/login", {"username": "alice", "password": "nope-nope"})
    assert r.status_code == 401 and "Wrong username or password" in r.get_data(as_text=True)
    r = post(client, "/login", {"username": "ghost", "password": "nope-nope"})
    assert r.status_code == 401


def test_user_requires_login(client):
    r = client.get("/user")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_admin_requires_admin(client):
    assert client.get("/admin").headers["Location"].endswith("/admin_login")
    signup(client)
    r = post(client, "/admin_login", {"username": "alice", "password": "password123"})
    assert r.status_code == 401  # regular users can't use admin login
    post(client, "/login", {"username": "alice", "password": "password123"})
    assert client.get("/admin").status_code == 302
    assert client.get("/admin/reset_password").status_code == 302


def test_admin_login_and_reset(client):
    signup(client)
    r = post(client, "/admin_login", {"username": "boss", "password": "adminpass123"})
    assert r.status_code == 302 and r.headers["Location"].endswith("/admin")
    page = client.get("/admin").get_data(as_text=True)
    assert "Welcome boss to the Admin Panel" in page
    assert "/admin/reset_password" in page

    r = post(client, "/admin/reset_password", {
        "username": "alice", "password": "newpass456", "confirm_password": "newpass456"})
    assert r.status_code == 302
    assert "has been reset" in client.get("/admin/reset_password").get_data(as_text=True)

    # Can't reset an admin's password through the panel
    r = post(client, "/admin/reset_password", {
        "username": "boss", "password": "hacked1234", "confirm_password": "hacked1234"})
    assert r.status_code == 400

    other = app.test_client()
    assert post(other, "/login", {"username": "alice", "password": "password123"}).status_code == 401
    assert post(other, "/login", {"username": "alice", "password": "newpass456"}).status_code == 302


def test_logout(client):
    signup(client)
    post(client, "/login", {"username": "alice", "password": "password123"})
    token = csrf(client, "/user")
    client.post("/logout", data={"csrf_token": token})
    assert client.get("/user").status_code == 302


def test_csrf_enforced(client):
    r = client.post("/login", data={"username": "boss", "password": "adminpass123"})
    assert r.status_code == 400


def test_open_redirect_blocked(client):
    signup(client)
    data = {"username": "alice", "password": "password123",
            "csrf_token": csrf(client, "/login")}
    r = client.post("/login?next=//evil.com", data=data)
    assert r.headers["Location"].endswith("/user")


def test_rate_limit(client):
    limiter.enabled = True
    limiter.reset()
    codes = [post(client, "/admin_login", {"username": "x", "password": "y"}).status_code
             for _ in range(7)]
    assert 429 in codes


def test_persistence_across_processes(client):
    """Data written by one process must be visible to a brand-new process."""
    signup(client, username="persisted")
    code = (
        "import os, sys; sys.path.insert(0, os.getcwd()); "
        "from app import app, User; "
        "ctx = app.app_context(); ctx.push(); "
        "print(User.query.filter_by(username='persisted').count())"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True,
                         text=True, env=os.environ.copy(), check=True)
    assert out.stdout.strip().endswith("1")


def test_create_admin_cli():
    runner = app.test_cli_runner()
    result = runner.invoke(args=["create-admin", "--username", "root",
                                 "--password", "rootpass123"])
    assert result.exit_code == 0, result.output
    with app.app_context():
        assert User.query.filter_by(username="root", is_admin=True).count() == 1
