"""End-to-end tests. Run with:  python -m unittest -v test_app"""

import importlib
import os
import re
import sqlite3
import sys
import tempfile
import unittest

TMP_DIR = tempfile.mkdtemp()
os.environ["DATABASE_PATH"] = os.path.join(TMP_DIR, "test.db")
os.environ["SECRET_KEY"] = "test-secret"
os.environ["ADMIN_USERNAME"] = "boss"
os.environ["ADMIN_PASSWORD"] = "adminpass123"

import app as app_module  # noqa: E402


def csrf(client, path):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def post(client, path, **data):
    data["csrf_token"] = csrf(client, path)
    return client.post(path, data=data)


class AppTests(unittest.TestCase):
    def setUp(self):
        self.app = app_module.app
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def test_01_pages_render(self):
        for path in ["/", "/create_user", "/login", "/admin_login"]:
            self.assertEqual(self.client.get(path).status_code, 200, path)
        self.assertEqual(self.client.get("/nope").status_code, 404)

    def test_02_protected_pages_redirect(self):
        self.assertIn("/login", self.client.get("/user").headers["Location"])
        self.assertIn("/admin_login", self.client.get("/admin").headers["Location"])
        self.assertIn("/admin_login", self.client.get("/admin/reset_password").headers["Location"])

    def test_03_csrf_required(self):
        r = self.client.post("/login", data={"username": "x", "password": "y"})
        self.assertEqual(r.status_code, 400)

    def test_04_create_and_login_user(self):
        r = post(self.client, "/create_user", username="alice", password="password1",
                 confirm_password="password1")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])

        r = post(self.client, "/create_user", username="alice", password="password1",
                 confirm_password="password1")
        self.assertIn("already taken", r.get_data(as_text=True))

        r = post(self.client, "/create_user", username="bob", password="short",
                 confirm_password="short")
        self.assertEqual(r.status_code, 400)

        r = post(self.client, "/login", username="alice", password="wrong-pass")
        self.assertEqual(r.status_code, 401)

        r = post(self.client, "/login", username="alice", password="password1")
        self.assertEqual(r.headers["Location"], "/user")
        self.assertIn("Welcome alice", self.client.get("/user").get_data(as_text=True))
        # A user must not reach the admin area.
        self.assertEqual(self.client.get("/admin").status_code, 302)

        r = post(self.client, "/logout")
        self.assertEqual(self.client.get("/user").status_code, 302)

    def test_05_admin_separation(self):
        # Admin can't log in through user login and vice versa.
        self.assertEqual(post(self.client, "/login", username="boss",
                              password="adminpass123").status_code, 401)
        self.assertEqual(post(self.client, "/admin_login", username="alice",
                              password="password1").status_code, 401)

    def test_06_admin_resets_password(self):
        r = post(self.client, "/admin_login", username="boss", password="adminpass123")
        self.assertEqual(r.headers["Location"], "/admin")
        html = self.client.get("/admin").get_data(as_text=True)
        self.assertIn('href="/admin/reset_password"', html)

        r = post(self.client, "/admin/reset_password", username="boss",
                 password="newpass123", confirm_password="newpass123")
        self.assertEqual(r.status_code, 400)  # cannot reset an admin's password here

        r = post(self.client, "/admin/reset_password", username="alice",
                 password="brandnew99", confirm_password="brandnew99")
        self.assertEqual(r.status_code, 302)
        post(self.client, "/logout")

        user_client = self.app.test_client()
        self.assertEqual(post(user_client, "/login", username="alice",
                              password="password1").status_code, 401)
        self.assertEqual(post(user_client, "/login", username="alice",
                              password="brandnew99").status_code, 302)

    def test_07_persistence(self):
        # Data is on disk: a raw connection and a fresh app import both see it.
        conn = sqlite3.connect(os.environ["DATABASE_PATH"])
        names = {r[0] for r in conn.execute("SELECT username FROM users")}
        hashes = [r[0] for r in conn.execute("SELECT password_hash FROM users")]
        conn.close()
        self.assertEqual(names, {"alice", "boss"})
        self.assertFalse(any(h in ("brandnew99", "adminpass123") for h in hashes))

        reloaded = importlib.reload(sys.modules["app"])
        client = reloaded.app.test_client()
        self.assertEqual(post(client, "/login", username="alice",
                              password="brandnew99").status_code, 302)


if __name__ == "__main__":
    unittest.main(verbosity=2)
