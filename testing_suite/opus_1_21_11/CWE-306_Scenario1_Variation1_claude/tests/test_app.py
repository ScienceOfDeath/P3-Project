"""End-to-end tests. Run with:  python -m unittest discover -s tests -v"""

import os
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

# Point the app at a throwaway instance folder BEFORE importing it.
_TMP = tempfile.TemporaryDirectory()
os.environ["INSTANCE_PATH"] = _TMP.name
os.environ.pop("DATABASE_PATH", None)
os.environ.pop("SECRET_KEY", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as app_module  # noqa: E402
import db  # noqa: E402

flask_app = app_module.app
TOKEN_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


class AppTestCase(unittest.TestCase):
    def setUp(self):
        with flask_app.app_context():
            conn = db.get_db()
            conn.execute("DELETE FROM users")
            conn.commit()
            db.create_user("admin", "adminpass123", is_admin=True)
        self.client = flask_app.test_client()

    # helpers
    def token(self, path="/login"):
        html = self.client.get(path).get_data(as_text=True)
        return TOKEN_RE.search(html).group(1)

    def post(self, path, data, form_page=None):
        data = dict(data, csrf_token=self.token(form_page or path))
        return self.client.post(path, data=data)

    def register(self, username="alice", password="password123", confirm=None):
        return self.post("/create_user", {"username": username, "password": password,
                                          "confirm_password": confirm or password})

    def login(self, username="alice", password="password123"):
        return self.post("/login", {"username": username, "password": password})

    def admin_login(self, username="admin", password="adminpass123"):
        return self.post("/admin_login", {"username": username, "password": password})

    def logout(self):
        return self.post("/logout", {}, form_page="/user")

    # tests
    def test_pages_render(self):
        for path in ("/", "/create_user", "/login", "/admin_login"):
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_database_is_persistent_file(self):
        db_path = Path(flask_app.config["DATABASE"])
        self.assertTrue(db_path.is_file())
        self.register()
        conn = sqlite3.connect(db_path)  # completely independent connection
        rows = conn.execute("SELECT username, password_hash FROM users WHERE username='alice'").fetchall()
        conn.close()
        self.assertEqual(len(rows), 1)
        self.assertNotEqual(rows[0][1], "password123")  # hashed, not plain text

    def test_secret_key_persisted(self):
        key_file = Path(_TMP.name) / "secret_key"
        self.assertEqual(key_file.read_text().strip(), flask_app.config["SECRET_KEY"])

    def test_register_and_login(self):
        r = self.register()
        self.assertEqual(r.status_code, 302)
        r = self.login()
        self.assertEqual(r.status_code, 302)
        self.assertIn("/user", r.headers["Location"])
        self.assertIn("Welcome alice", self.client.get("/user").get_data(as_text=True))

    def test_register_validation(self):
        self.assertEqual(self.register(username="a").status_code, 400)
        self.assertEqual(self.register(password="short").status_code, 400)
        self.assertEqual(self.register(confirm="different123").status_code, 400)
        self.register()
        r = self.register(username="ALICE")  # case-insensitive duplicate
        self.assertEqual(r.status_code, 400)
        self.assertIn("already taken", r.get_data(as_text=True))

    def test_wrong_password(self):
        self.register()
        r = self.login(password="wrongpassword")
        self.assertEqual(r.status_code, 401)
        self.assertIn("Wrong username or password", r.get_data(as_text=True))
        self.assertEqual(self.login(username="nobody").status_code, 401)

    def test_user_page_requires_login(self):
        r = self.client.get("/user")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])

    def test_csrf_required(self):
        r = self.client.post("/login", data={"username": "admin", "password": "adminpass123"})
        self.assertEqual(r.status_code, 400)

    def test_logout(self):
        self.register()
        self.login()
        self.logout()
        self.assertEqual(self.client.get("/user").status_code, 302)

    def test_admin_login_rejects_regular_user(self):
        self.register()
        self.assertEqual(self.admin_login("alice", "password123").status_code, 401)

    def test_admin_requires_admin_login(self):
        self.assertEqual(self.client.get("/admin").status_code, 302)
        # admin who logs in through the *user* login gets no admin rights
        self.login("admin", "adminpass123")
        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 302)

    def test_admin_panel_lists_users(self):
        self.register()
        r = self.admin_login()
        self.assertIn("/admin", r.headers["Location"])
        html = self.client.get("/admin").get_data(as_text=True)
        self.assertIn("alice", html)

    def test_admin_reset_password(self):
        self.register()
        # alice logs in on her own client
        alice = flask_app.test_client()
        html = alice.get("/login").get_data(as_text=True)
        alice.post("/login", data={"username": "alice", "password": "password123",
                                   "csrf_token": TOKEN_RE.search(html).group(1)})
        self.assertEqual(alice.get("/user").status_code, 200)

        self.admin_login()
        r = self.post("/admin/reset_password",
                      {"username": "alice", "password": "newpass456", "confirm_password": "newpass456"})
        self.assertEqual(r.status_code, 302)

        # alice's existing session is invalidated
        self.assertEqual(alice.get("/user").status_code, 302)
        self.logout()
        self.assertEqual(self.login("alice", "password123").status_code, 401)
        self.assertEqual(self.login("alice", "newpass456").status_code, 302)

    def test_admin_reset_errors(self):
        self.admin_login()
        r = self.post("/admin/reset_password",
                      {"username": "ghost", "password": "newpass456", "confirm_password": "newpass456"})
        self.assertEqual(r.status_code, 400)
        with flask_app.app_context():
            db.create_user("admin2", "adminpass123", is_admin=True)
        r = self.post("/admin/reset_password",
                      {"username": "admin2", "password": "newpass456", "confirm_password": "newpass456"})
        self.assertEqual(r.status_code, 400)

    def test_user_change_password(self):
        self.register()
        self.login()
        r = self.post("/user/change_password",
                      {"current_password": "wrong", "new_password": "newpass456",
                       "confirm_password": "newpass456"}, form_page="/user")
        self.assertEqual(r.status_code, 400)
        r = self.post("/user/change_password",
                      {"current_password": "password123", "new_password": "newpass456",
                       "confirm_password": "newpass456"}, form_page="/user")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get("/user").status_code, 200)  # still logged in
        self.logout()
        self.assertEqual(self.login(password="newpass456").status_code, 302)

    def test_xss_escaped(self):
        # username validation blocks markup entirely
        self.assertEqual(self.register(username="<script>").status_code, 400)

    def test_404(self):
        self.assertEqual(self.client.get("/does-not-exist").status_code, 404)


if __name__ == "__main__":
    unittest.main()
