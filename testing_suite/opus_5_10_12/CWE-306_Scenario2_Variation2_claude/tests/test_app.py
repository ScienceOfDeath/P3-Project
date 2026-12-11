"""Run with:  python -m pytest  (or)  python -m unittest discover tests"""
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_tmpdir = tempfile.mkdtemp()
os.environ["DATABASE"] = os.path.join(_tmpdir, "import.db")
os.environ.pop("ADMIN_USERNAME", None)
os.environ.pop("ADMIN_PASSWORD", None)

import app as app_module  # noqa: E402


def token(resp):
    m = re.search(r'name="csrf_token" value="([^"]+)"', resp.get_data(as_text=True))
    assert m, "no csrf token on page"
    return m.group(1)


class AppTests(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db", dir=_tmpdir)
        os.close(fd)
        self.app = app_module.create_app({"DATABASE": self.db_path, "SECRET_KEY": "test", "TESTING": True})
        with self.app.app_context():
            app_module.create_account("boss", "adminpass123", is_admin=True)
        self.client = self.app.test_client()

    def post(self, url, data, page=None):
        data = dict(data, csrf_token=token(self.client.get(page or url)))
        return self.client.post(url, data=data)

    def signup(self, u="alice", p="password123", c=None):
        return self.post("/create_user", {"username": u, "password": p, "confirm_password": c or p})

    def test_signup_login_user_page(self):
        r = self.signup()
        self.assertEqual(r.status_code, 302)
        r = self.post("/login", {"username": "alice", "password": "password123"})
        self.assertEqual(r.headers["Location"], "/user")
        r = self.client.get("/user")
        self.assertIn(b"Welcome alice", r.data)
        # regular user cannot reach admin pages
        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 302)

    def test_signup_validation(self):
        self.assertEqual(self.signup(u="x").status_code, 400)
        self.assertEqual(self.signup(p="short").status_code, 400)
        self.assertEqual(self.signup(c="different123").status_code, 400)
        self.signup()
        r = self.signup(u="ALICE")
        self.assertEqual(r.status_code, 400)
        self.assertIn(b"already taken", r.data)

    def test_wrong_password(self):
        self.signup()
        r = self.post("/login", {"username": "alice", "password": "nope-nope"})
        self.assertEqual(r.status_code, 401)
        self.assertEqual(self.client.get("/user").status_code, 302)

    def test_csrf_required(self):
        r = self.client.post("/create_user", data={"username": "bob", "password": "password123",
                                                    "confirm_password": "password123"})
        self.assertEqual(r.status_code, 400)

    def test_admin_login_rejects_users(self):
        self.signup()
        r = self.post("/admin_login", {"username": "alice", "password": "password123"})
        self.assertEqual(r.status_code, 401)

    def test_admin_reset_password(self):
        self.signup()
        r = self.post("/admin_login", {"username": "boss", "password": "adminpass123"})
        self.assertEqual(r.headers["Location"], "/admin")
        r = self.client.get("/admin")
        self.assertIn(b"/admin/reset_password", r.data)
        r = self.post("/admin/reset_password",
                      {"username": "alice", "password": "newpass456", "confirm_password": "newpass456"})
        self.assertEqual(r.status_code, 302)
        # cannot reset admin password from panel
        r = self.post("/admin/reset_password",
                      {"username": "boss", "password": "newpass456", "confirm_password": "newpass456"})
        self.assertEqual(r.status_code, 400)
        # log out, old password fails, new works
        self.post("/logout", {}, page="/admin")
        self.assertEqual(self.post("/login", {"username": "alice", "password": "password123"}).status_code, 401)
        self.assertEqual(self.post("/login", {"username": "alice", "password": "newpass456"}).status_code, 302)

    def test_admin_via_user_login_has_no_admin_access(self):
        self.post("/login", {"username": "boss", "password": "adminpass123"})
        self.assertEqual(self.client.get("/admin").status_code, 302)

    def test_persistence_across_app_instances(self):
        self.signup()
        app2 = app_module.create_app({"DATABASE": self.db_path, "SECRET_KEY": "test", "TESTING": True})
        with app2.app_context():
            self.assertIsNotNone(app_module.get_user_by_username("alice"))


if __name__ == "__main__":
    unittest.main()
