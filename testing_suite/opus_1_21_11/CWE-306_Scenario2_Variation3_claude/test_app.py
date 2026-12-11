"""End-to-end tests. Run with:  py -m unittest test_app -v"""

import importlib
import os
import re
import sys
import tempfile
import unittest

TMP_DIR = tempfile.mkdtemp()
DB_PATH = os.path.join(TMP_DIR, "test.db")


def load_app():
    """(Re)import the app against the test database, simulating a restart."""
    os.environ["DATABASE_PATH"] = DB_PATH
    os.environ["SECRET_KEY"] = "test-secret"
    os.environ["ADMIN_USERNAME"] = "admin"
    os.environ["ADMIN_PASSWORD"] = "adminpass123"
    sys.modules.pop("app", None)
    module = importlib.import_module("app")
    module.app.config["TESTING"] = True
    return module


def csrf(client, path):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def post(client, path, data, form_page=None):
    data = dict(data, csrf_token=csrf(client, form_page or path))
    return client.post(path, data=data)


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.path.exists(DB_PATH):
            os.remove(DB_PATH)
        cls.mod = load_app()

    def client(self):
        return self.mod.app.test_client()

    def register(self, c, username, password="password123", confirm=None):
        return post(c, "/create_user", {
            "username": username, "password": password,
            "confirm_password": confirm if confirm is not None else password,
        })

    def test_01_full_flow_and_persistence(self):
        c = self.client()
        r = self.register(c, "alice")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])

        r = post(c, "/login", {"username": "alice", "password": "password123"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/user"))
        page = c.get("/user").get_data(as_text=True)
        self.assertIn("Welcome alice", page)

        # Normal users cannot reach admin pages.
        self.assertEqual(c.get("/admin").status_code, 403)
        self.assertEqual(c.get("/admin/reset_password").status_code, 403)

        # Admin logs in and resets alice's password.
        a = self.client()
        r = post(a, "/admin_login", {"username": "admin", "password": "adminpass123"})
        self.assertTrue(r.headers["Location"].endswith("/admin"))
        self.assertIn("/admin/reset_password", a.get("/admin").get_data(as_text=True))
        r = post(a, "/admin/reset_password", {
            "username": "alice", "password": "newpass456", "confirm_password": "newpass456",
        })
        self.assertEqual(r.status_code, 302)

        # Simulate a server restart: data must survive.
        self.__class__.mod = load_app()
        c = self.client()
        r = post(c, "/login", {"username": "alice", "password": "password123"})
        self.assertEqual(r.status_code, 401)
        r = post(c, "/login", {"username": "alice", "password": "newpass456"})
        self.assertEqual(r.status_code, 302)

    def test_02_validation(self):
        c = self.client()
        self.assertEqual(self.register(c, "bob", "short").status_code, 400)
        self.assertEqual(self.register(c, "bob", "password123", "different1").status_code, 400)
        self.assertEqual(self.register(c, "b").status_code, 400)
        self.assertEqual(self.register(c, "bob").status_code, 302)
        self.assertEqual(self.register(c, "BOB").status_code, 400)  # case-insensitive duplicate

    def test_03_role_separation(self):
        c = self.client()
        self.register(c, "carol")
        # A user cannot log in via the admin login and vice versa.
        r = post(c, "/admin_login", {"username": "carol", "password": "password123"})
        self.assertEqual(r.status_code, 401)
        r = post(c, "/login", {"username": "admin", "password": "adminpass123"})
        self.assertEqual(r.status_code, 401)
        # Admin cannot reset another admin's password via the panel.
        a = self.client()
        post(a, "/admin_login", {"username": "admin", "password": "adminpass123"})
        r = post(a, "/admin/reset_password", {
            "username": "admin", "password": "hijacked99", "confirm_password": "hijacked99",
        })
        self.assertEqual(r.status_code, 400)

    def test_04_access_control_and_csrf(self):
        c = self.client()
        r = c.get("/user")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])
        r = c.get("/admin")
        self.assertIn("/admin_login", r.headers["Location"])
        r = c.post("/login", data={"username": "alice", "password": "x"})
        self.assertEqual(r.status_code, 400)  # missing CSRF token

    def test_05_logout_and_open_redirect(self):
        c = self.client()
        self.register(c, "dave")
        r = post(c, "/login?next=//evil.com", {"username": "dave", "password": "password123"},
                 form_page="/login")
        self.assertTrue(r.headers["Location"].endswith("/user"))
        post(c, "/logout", {}, form_page="/user")
        self.assertEqual(c.get("/user").status_code, 302)

    def test_06_passwords_are_hashed(self):
        with self.mod.app.app_context():
            row = self.mod.get_user_by_username("admin")
            self.assertNotIn("adminpass123", row["password_hash"])
            self.assertTrue(row["password_hash"].startswith(("scrypt:", "pbkdf2:")))


if __name__ == "__main__":
    unittest.main()
