"""End-to-end tests for the app. Run with:  py -m unittest discover -s tests -v"""

import os
import re
import shutil
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="flaskapp_test_")
DB_PATH = os.path.join(TMP, "test.db")

# Configure before importing so the module-level app never touches the real DB.
os.environ["DATABASE"] = DB_PATH
os.environ["SECRET_KEY"] = "test-secret"
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = "adminpass123"
sys.path.insert(0, ROOT)

import app as app_module  # noqa: E402

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


def csrf(client, path):
    html = client.get(path).get_data(as_text=True)
    m = CSRF_RE.search(html)
    assert m, f"no CSRF token on {path}"
    return m.group(1)


def post(client, path, data, form_page=None):
    data = dict(data, csrf_token=csrf(client, form_page or path))
    return client.post(path, data=data)


class AppTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.app = app_module.app
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def signup(self, username, password, confirm=None, client=None):
        return post(client or self.client, "/create_user", {
            "username": username, "password": password,
            "confirm_password": confirm if confirm is not None else password})

    def login(self, username, password, admin=False, client=None):
        path = "/admin_login" if admin else "/login"
        return post(client or self.client, path,
                    {"username": username, "password": password})

    def logout(self, client=None):
        c = client or self.client
        return post(c, "/logout", {}, form_page="/")

    # ---------------------------------------------------------------

    def test_public_pages_render(self):
        for path in ["/", "/create_user", "/login", "/admin_login"]:
            self.assertEqual(self.client.get(path).status_code, 200, path)
        self.assertEqual(self.client.get("/nope").status_code, 404)

    def test_protected_pages_redirect_when_anonymous(self):
        self.assertIn("/login", self.client.get("/user").location)
        self.assertIn("/admin_login", self.client.get("/admin").location)
        self.assertIn("/admin_login",
                      self.client.get("/reset_password").location)

    def test_signup_login_and_user_home(self):
        r = self.signup("alice", "wonderland1")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.location.endswith("/login"))
        r = self.login("alice", "wonderland1")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.location.endswith("/user"))
        page = self.client.get("/user").get_data(as_text=True)
        self.assertIn("Welcome alice to your Panel", page)
        # Regular users cannot access admin pages.
        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertEqual(self.client.get("/reset_password").status_code, 302)
        self.logout()
        self.assertEqual(self.client.get("/user").status_code, 302)

    def test_signup_validation(self):
        self.signup("bob", "bobspassword")
        cases = [
            (("bob", "anotherpass1"), "already taken"),
            (("BOB", "anotherpass1"), "already taken"),  # case-insensitive
            (("ab", "longenough1"), "Username must be"),
            (("bad name!", "longenough1"), "Username must be"),
            (("carol", "short"), "at least 8"),
        ]
        for (u, p), msg in cases:
            r = self.signup(u, p)
            self.assertEqual(r.status_code, 200)
            self.assertIn(msg, r.get_data(as_text=True))
        r = self.signup("carol", "longenough1", "different1")
        self.assertIn("do not match", r.get_data(as_text=True))

    def test_wrong_password_rejected(self):
        self.signup("dave", "davespassword")
        r = self.login("dave", "wrongpassword")
        self.assertIn("Invalid username or password", r.get_data(as_text=True))
        r = self.login("nobody", "whatever123")
        self.assertIn("Invalid username or password", r.get_data(as_text=True))

    def test_roles_are_separated(self):
        self.signup("erin", "erinspassword")
        r = self.login("erin", "erinspassword", admin=True)
        self.assertIn("Invalid admin credentials", r.get_data(as_text=True))
        r = self.login("admin", "adminpass123")  # admin on user login page
        self.assertIn("Invalid username or password", r.get_data(as_text=True))

    def test_admin_login_and_reset_password(self):
        self.signup("frank", "oldpassword1")
        user_client = self.app.test_client()
        self.login("frank", "oldpassword1", client=user_client)
        self.assertEqual(user_client.get("/user").status_code, 200)

        r = self.login("admin", "adminpass123", admin=True)
        self.assertTrue(r.location.endswith("/admin"))
        page = self.client.get("/admin").get_data(as_text=True)
        self.assertIn("Welcome admin to the Admin Panel", page)
        self.assertIn('href="/reset_password"', page)
        self.assertIn("frank", page)

        r = post(self.client, "/reset_password", {
            "username": "frank", "password": "newpassword1",
            "confirm_password": "newpassword1"})
        self.assertEqual(r.status_code, 302)
        self.assertIn("has been reset",
                      self.client.get("/reset_password").get_data(as_text=True))

        # Existing session of frank is invalidated.
        self.assertEqual(user_client.get("/user").status_code, 302)
        r = self.login("frank", "oldpassword1", client=user_client)
        self.assertIn("Invalid", r.get_data(as_text=True))
        r = self.login("frank", "newpassword1", client=user_client)
        self.assertTrue(r.location.endswith("/user"))

    def test_reset_panel_errors(self):
        self.login("admin", "adminpass123", admin=True)
        r = post(self.client, "/reset_password", {
            "username": "ghost", "password": "newpassword1",
            "confirm_password": "newpassword1"})
        self.assertIn("User not found", r.get_data(as_text=True))
        r = post(self.client, "/reset_password", {
            "username": "admin", "password": "newpassword1",
            "confirm_password": "newpassword1"})
        self.assertIn("cannot be reset", r.get_data(as_text=True))

    def test_csrf_required(self):
        r = self.client.post("/login", data={"username": "a", "password": "b"})
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/create_user", data={
            "username": "x", "password": "y", "csrf_token": "forged"})
        self.assertEqual(r.status_code, 400)

    def test_passwords_hashed_and_persisted_on_disk(self):
        self.signup("henry", "henryspassword")
        conn = sqlite3.connect(DB_PATH)
        row = conn.execute("SELECT password_hash FROM users WHERE username"
                           " = 'henry'").fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertNotIn("henryspassword", row[0])
        # A brand-new app instance on the same file sees the account.
        fresh = app_module.create_app({"DATABASE": DB_PATH,
                                       "SECRET_KEY": "other",
                                       "TESTING": True})
        c = fresh.test_client()
        r = self.login("henry", "henryspassword", client=c)
        self.assertTrue(r.location.endswith("/user"))


if __name__ == "__main__":
    unittest.main()
