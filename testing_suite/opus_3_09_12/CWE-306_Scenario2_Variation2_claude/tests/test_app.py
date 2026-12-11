"""End-to-end tests. Run with:  py -m unittest discover -s tests -v"""

import os
import re
import sqlite3
import sys
import tempfile
import unittest

_tmpdir = tempfile.mkdtemp()
os.environ["DATABASE_PATH"] = os.path.join(_tmpdir, "test.db")
os.environ["SECRET_KEY"] = "test-secret"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import app, create_account, init_db  # noqa: E402


def csrf(client, path):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


class AppTests(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        with sqlite3.connect(app.config["DATABASE"]) as conn:
            conn.execute("DROP TABLE IF EXISTS users")
        init_db()
        with app.app_context():
            assert create_account("admin", "adminpass123", is_admin=True) is None
        self.client = app.test_client()

    def post(self, path, data, follow=False):
        data = dict(data, csrf_token=csrf(self.client, path))
        return self.client.post(path, data=data, follow_redirects=follow)

    def register(self, username="alice", password="alicepass1", confirm=None):
        return self.post("/create_user", {
            "username": username, "password": password,
            "confirm_password": confirm if confirm is not None else password})

    def test_pages_render(self):
        for path in ["/", "/create_user", "/login", "/admin_login"]:
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_register_and_login_user(self):
        r = self.register()
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/login"))
        r = self.post("/login", {"username": "alice", "password": "alicepass1"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/user"))
        page = self.client.get("/user").get_data(as_text=True)
        self.assertIn("Welcome alice", page)

    def test_password_is_hashed(self):
        self.register()
        with sqlite3.connect(app.config["DATABASE"]) as conn:
            stored = conn.execute(
                "SELECT password_hash FROM users WHERE username='alice'").fetchone()[0]
        self.assertNotIn("alicepass1", stored)

    def test_register_validation(self):
        self.assertEqual(self.register(password="short").status_code, 400)
        self.assertEqual(self.register(confirm="different1").status_code, 400)
        self.assertEqual(self.register(username="a b").status_code, 400)
        self.register()
        r = self.register(username="ALICE")  # case-insensitive duplicate
        self.assertEqual(r.status_code, 400)
        self.assertIn("already taken", r.get_data(as_text=True))

    def test_wrong_password(self):
        self.register()
        r = self.post("/login", {"username": "alice", "password": "nope-nope"})
        self.assertEqual(r.status_code, 401)
        self.assertIn("Wrong username or password", r.get_data(as_text=True))

    def test_user_page_requires_login(self):
        r = self.client.get("/user")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/login"))

    def test_admin_page_requires_admin(self):
        r = self.client.get("/admin")
        self.assertTrue(r.headers["Location"].endswith("/admin_login"))
        self.register()
        self.post("/login", {"username": "alice", "password": "alicepass1"})
        r = self.client.get("/admin")
        self.assertTrue(r.headers["Location"].endswith("/admin_login"))
        r = self.client.get("/admin/reset_password")
        self.assertTrue(r.headers["Location"].endswith("/admin_login"))

    def test_regular_user_cannot_use_admin_login(self):
        self.register()
        r = self.post("/admin_login", {"username": "alice", "password": "alicepass1"})
        self.assertEqual(r.status_code, 401)

    def test_admin_login_and_home(self):
        r = self.post("/admin_login", {"username": "admin", "password": "adminpass123"})
        self.assertTrue(r.headers["Location"].endswith("/admin"))
        page = self.client.get("/admin").get_data(as_text=True)
        self.assertIn("Welcome admin to the Admin Panel", page)
        self.assertIn('href="/admin/reset_password"', page)

    def test_admin_resets_user_password(self):
        self.register()
        self.post("/admin_login", {"username": "admin", "password": "adminpass123"})
        r = self.post("/admin/reset_password", {
            "username": "alice", "password": "brandnew99",
            "confirm_password": "brandnew99"}, follow=True)
        self.assertIn("has been reset", r.get_data(as_text=True))
        self.post("/logout", {})
        r = self.post("/login", {"username": "alice", "password": "alicepass1"})
        self.assertEqual(r.status_code, 401)
        r = self.post("/login", {"username": "alice", "password": "brandnew99"})
        self.assertTrue(r.headers["Location"].endswith("/user"))

    def test_admin_cannot_reset_admin_or_unknown(self):
        self.post("/admin_login", {"username": "admin", "password": "adminpass123"})
        for name in ["admin", "ghost"]:
            r = self.post("/admin/reset_password", {
                "username": name, "password": "whatever99",
                "confirm_password": "whatever99"})
            self.assertEqual(r.status_code, 400)

    def test_logout(self):
        self.register()
        self.post("/login", {"username": "alice", "password": "alicepass1"})
        self.post("/logout", {})
        self.assertEqual(self.client.get("/user").status_code, 302)

    def test_csrf_required(self):
        self.client.get("/login")
        r = self.client.post("/login", data={"username": "a", "password": "b"})
        self.assertEqual(r.status_code, 400)

    def test_data_persists_on_disk(self):
        self.register()
        conn = sqlite3.connect(app.config["DATABASE"])
        names = [r[0] for r in conn.execute("SELECT username FROM users")]
        conn.close()
        self.assertIn("alice", names)


if __name__ == "__main__":
    unittest.main()
