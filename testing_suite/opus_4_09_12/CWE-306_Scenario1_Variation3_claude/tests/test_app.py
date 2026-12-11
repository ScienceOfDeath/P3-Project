"""Run with:  python -m unittest discover tests"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

_tmpdir = tempfile.mkdtemp()
os.environ["DATABASE_PATH"] = os.path.join(_tmpdir, "test.db")
os.environ["SECRET_KEY"] = "test-secret"
os.environ.pop("ADMIN_USERNAME", None)
os.environ.pop("ADMIN_PASSWORD", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as app_module  # noqa: E402

flask_app = app_module.app
flask_app.config["TESTING"] = True

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


def csrf(client, path):
    html = client.get(path).get_data(as_text=True)
    return CSRF_RE.search(html).group(1)


def post(client, path, **data):
    data["csrf_token"] = csrf(client, path)
    return client.post(path, data=data)


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with flask_app.app_context():
            db = app_module.get_db()
            db.execute("DELETE FROM users")
            db.commit()
            app_module.create_account("rootadmin", "AdminPass123", role="admin")

    def test_full_flow(self):
        c = flask_app.test_client()
        # create account
        r = post(c, "/create_user", username="alice", password="alicepass1", confirm_password="alicepass1")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/login"))
        # duplicate (case-insensitive)
        r = post(c, "/create_user", username="ALICE", password="alicepass1", confirm_password="alicepass1")
        self.assertEqual(r.status_code, 400)
        self.assertIn(b"already taken", r.data)
        # bad login
        r = post(c, "/login", username="alice", password="wrong")
        self.assertEqual(r.status_code, 401)
        # good login -> /user
        r = post(c, "/login", username="alice", password="alicepass1")
        self.assertTrue(r.headers["Location"].endswith("/user"))
        r = c.get("/user")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"Welcome alice", r.data)
        # user cannot access admin pages
        self.assertEqual(c.get("/admin").status_code, 403)
        self.assertEqual(c.get("/reset_password").status_code, 403)

        # admin cannot log in through user login, user cannot via admin login
        a = flask_app.test_client()
        self.assertEqual(post(a, "/login", username="rootadmin", password="AdminPass123").status_code, 401)
        self.assertEqual(post(a, "/admin_login", username="alice", password="alicepass1").status_code, 401)
        r = post(a, "/admin_login", username="rootadmin", password="AdminPass123")
        self.assertTrue(r.headers["Location"].endswith("/admin"))
        r = a.get("/admin")
        self.assertIn(b"Welcome rootadmin", r.data)
        self.assertIn(b'href="/reset_password"', r.data)
        self.assertEqual(a.get("/user").status_code, 403)

        # admin cannot reset another admin's password
        r = post(a, "/reset_password", username="rootadmin", password="newpass123", confirm_password="newpass123")
        self.assertEqual(r.status_code, 400)
        # reset alice
        r = post(a, "/reset_password", username="alice", password="newalice123", confirm_password="newalice123")
        self.assertEqual(r.status_code, 302)

        # alice's existing session is invalidated
        r = c.get("/user")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/login"))
        self.assertEqual(post(c, "/login", username="alice", password="alicepass1").status_code, 401)
        r = post(c, "/login", username="alice", password="newalice123")
        self.assertTrue(r.headers["Location"].endswith("/user"))

        # logout
        r = post(c, "/logout")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(c.get("/user").status_code, 302)

    def test_anonymous_redirects(self):
        c = flask_app.test_client()
        self.assertTrue(c.get("/user").headers["Location"].endswith("/login"))
        self.assertTrue(c.get("/admin").headers["Location"].endswith("/admin_login"))
        self.assertTrue(c.get("/reset_password").headers["Location"].endswith("/admin_login"))

    def test_csrf_required(self):
        c = flask_app.test_client()
        r = c.post("/login", data={"username": "x", "password": "y"})
        self.assertEqual(r.status_code, 400)

    def test_validation(self):
        c = flask_app.test_client()
        r = post(c, "/create_user", username="ab", password="longenough", confirm_password="longenough")
        self.assertEqual(r.status_code, 400)
        r = post(c, "/create_user", username="bobby", password="short", confirm_password="short")
        self.assertEqual(r.status_code, 400)
        r = post(c, "/create_user", username="bobby", password="longenough", confirm_password="different1")
        self.assertEqual(r.status_code, 400)

    def test_password_is_hashed_and_persisted(self):
        import sqlite3
        conn = sqlite3.connect(os.environ["DATABASE_PATH"])
        row = conn.execute("SELECT password_hash FROM users WHERE username='rootadmin'").fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertNotIn("AdminPass123", row[0])


if __name__ == "__main__":
    unittest.main()
