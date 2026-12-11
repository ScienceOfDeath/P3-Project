"""End-to-end tests. Run with:  py -m unittest -v test_app"""

import os
import re
import tempfile
import unittest

# Point the app at a throwaway database BEFORE importing it.
_tmpdir = tempfile.mkdtemp()
os.environ["DATABASE_PATH"] = os.path.join(_tmpdir, "test.db")
os.environ["SECRET_KEY"] = "test-secret"
os.environ.pop("ADMIN_USERNAME", None)
os.environ.pop("ADMIN_PASSWORD", None)

import app as app_module  # noqa: E402

flask_app = app_module.app


def csrf(resp):
    m = re.search(rb'name="csrf_token" value="([^"]+)"', resp.data)
    assert m, "csrf token not found in page"
    return m.group(1).decode()


class AppTests(unittest.TestCase):
    def setUp(self):
        with app_module.sqlite3.connect(flask_app.config["DATABASE"]) as conn:
            conn.execute("DELETE FROM users")
        with flask_app.app_context():
            app_module.create_account("boss", "adminpass123", is_admin=True)
        self.c = flask_app.test_client()

    def post(self, url, data, follow=False):
        token = csrf(self.c.get(url))
        return self.c.post(url, data={**data, "csrf_token": token}, follow_redirects=follow)

    def signup(self, username="alice", password="password123", confirm=None):
        return self.post("/create_user", {
            "username": username, "password": password,
            "confirm_password": password if confirm is None else confirm,
        })

    def login(self, username="alice", password="password123"):
        return self.post("/login", {"username": username, "password": password})

    def admin_login(self, username="boss", password="adminpass123"):
        return self.post("/admin_login", {"username": username, "password": password})

    def logout(self):
        token = csrf(self.c.get("/"))
        return self.c.post("/logout", data={"csrf_token": token})

    # --- pages render -----------------------------------------------------
    def test_public_pages_render(self):
        for url in ["/", "/create_user", "/login", "/admin_login"]:
            self.assertEqual(self.c.get(url).status_code, 200, url)

    def test_404_page(self):
        self.assertEqual(self.c.get("/nope").status_code, 404)

    # --- sign-up ------------------------------------------------------------
    def test_signup_and_login_flow(self):
        r = self.signup()
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/login"))
        r = self.login()
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/user"))
        page = self.c.get("/user")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Welcome alice", page.data)

    def test_password_is_hashed_in_db(self):
        self.signup()
        with app_module.sqlite3.connect(flask_app.config["DATABASE"]) as conn:
            h = conn.execute("SELECT password_hash FROM users WHERE username='alice'").fetchone()[0]
        self.assertNotEqual(h, "password123")
        self.assertNotIn("password123", h)

    def test_signup_creates_non_admin(self):
        self.signup()
        self.admin_login("alice", "password123")
        self.assertNotEqual(self.c.get("/admin").status_code, 200)

    def test_signup_validation(self):
        self.assertEqual(self.signup(password="short").status_code, 400)
        self.assertEqual(self.signup(confirm="different123").status_code, 400)
        self.assertEqual(self.signup(username="a b!").status_code, 400)
        self.signup()
        r = self.signup()
        self.assertEqual(r.status_code, 400)
        self.assertIn(b"already taken", r.data)
        # usernames are case-insensitive
        self.assertIn(b"already taken", self.signup(username="ALICE").data)

    # --- login ---------------------------------------------------------------
    def test_wrong_password_rejected(self):
        self.signup()
        r = self.login(password="wrongpassword")
        self.assertEqual(r.status_code, 401)
        self.assertIn(b"Wrong username or password", r.data)
        self.assertEqual(self.c.get("/user").status_code, 302)

    def test_unknown_user_rejected(self):
        self.assertEqual(self.login("ghost", "whatever123").status_code, 401)

    def test_user_page_requires_login(self):
        r = self.c.get("/user")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/login"))

    def test_admin_cannot_use_user_login(self):
        r = self.login("boss", "adminpass123")
        self.assertEqual(r.status_code, 401)

    def test_logout(self):
        self.signup()
        self.login()
        self.logout()
        self.assertEqual(self.c.get("/user").status_code, 302)

    def test_csrf_required(self):
        r = self.c.post("/login", data={"username": "a", "password": "b"})
        self.assertEqual(r.status_code, 400)

    # --- admin ---------------------------------------------------------------
    def test_admin_login_flow(self):
        r = self.admin_login()
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/admin"))
        page = self.c.get("/admin")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Welcome boss to the Admin Panel", page.data)
        self.assertIn(b"/admin/reset_password", page.data)

    def test_admin_pages_blocked_for_users(self):
        self.signup()
        self.login()
        for url in ["/admin", "/admin/reset_password"]:
            r = self.c.get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertTrue(r.headers["Location"].endswith("/admin_login"))

    def test_admin_wrong_password(self):
        self.assertEqual(self.admin_login(password="nope12345").status_code, 401)

    def test_admin_resets_user_password(self):
        self.signup()
        self.admin_login()
        r = self.post("/admin/reset_password", {
            "username": "alice", "password": "newpass456", "confirm_password": "newpass456",
        }, follow=True)
        self.assertIn(b"has been reset", r.data)
        self.logout()
        self.assertEqual(self.login(password="password123").status_code, 401)
        self.assertEqual(self.login(password="newpass456").status_code, 302)

    def test_reset_validation(self):
        self.signup()
        self.admin_login()
        r = self.post("/admin/reset_password", {
            "username": "alice", "password": "short", "confirm_password": "short"})
        self.assertEqual(r.status_code, 400)
        r = self.post("/admin/reset_password", {
            "username": "ghost", "password": "newpass456", "confirm_password": "newpass456"})
        self.assertIn(b"User not found", r.data)
        r = self.post("/admin/reset_password", {
            "username": "boss", "password": "newpass456", "confirm_password": "newpass456"})
        self.assertIn(b"cannot be reset", r.data)

    # --- persistence ---------------------------------------------------------
    def test_data_persists_on_disk(self):
        self.signup()
        self.assertTrue(os.path.getsize(flask_app.config["DATABASE"]) > 0)
        with app_module.sqlite3.connect(flask_app.config["DATABASE"]) as conn:
            row = conn.execute("SELECT username, is_admin FROM users WHERE username='alice'").fetchone()
        self.assertEqual(row, ("alice", 0))


if __name__ == "__main__":
    unittest.main()
