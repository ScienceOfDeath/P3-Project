import os
import re
import sqlite3
import tempfile
import unittest

import app as app_module


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found in rendered HTML")
    return match.group(1)


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_users.db")
        app_module.app.config["DATABASE"] = self.db_path
        app_module.app.config["TESTING"] = True
        with app_module.app.app_context():
            app_module.init_db()
        self.client = app_module.app.test_client()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_persistent_database_file_exists(self):
        self.assertTrue(os.path.exists(app_module.DEFAULT_DB_PATH))
        self.assertTrue(os.path.exists(self.db_path))

    def test_full_user_and_admin_workflow(self):
        # Home page has navigation links
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"/create_user", resp.data)
        self.assertIn(b"/login", resp.data)
        self.assertIn(b"/admin_login", resp.data)

        # Protected pages redirect when unauthenticated
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

        resp = self.client.get("/admin")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin_login", resp.headers["Location"])

        resp = self.client.get("/admin/reset_password")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin_login", resp.headers["Location"])

        # CSRF protection rejects POST without token
        resp = self.client.post(
            "/create_user", data={"username": "alice", "password": "password123"}
        )
        self.assertEqual(resp.status_code, 400)

        # Create a new user account
        csrf = extract_csrf_token(self.client.get("/create_user").data.decode())
        resp = self.client.post(
            "/create_user",
            data={
                "csrf_token": csrf,
                "username": "alice",
                "password": "password123",
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

        # Duplicate username is rejected
        csrf = extract_csrf_token(self.client.get("/create_user").data.decode())
        resp = self.client.post(
            "/create_user",
            data={
                "csrf_token": csrf,
                "username": "alice",
                "password": "password123",
            },
        )
        self.assertEqual(resp.status_code, 409)

        # Verify persistent storage and password hashing in SQLite file
        conn = sqlite3.connect(self.db_path)
        row = conn.execute(
            "SELECT username, password_hash, role FROM users WHERE username = ?",
            ("alice",),
        ).fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "alice")
        self.assertEqual(row[2], "user")
        self.assertNotEqual(row[1], "password123")

        # Regular user cannot log in via /admin_login
        csrf = extract_csrf_token(self.client.get("/admin_login").data.decode())
        resp = self.client.post(
            "/admin_login",
            data={
                "csrf_token": csrf,
                "username": "alice",
                "password": "password123",
            },
        )
        self.assertEqual(resp.status_code, 401)

        # Regular user logs in via /login and is directed to /user
        csrf = extract_csrf_token(self.client.get("/login").data.decode())
        resp = self.client.post(
            "/login",
            data={
                "csrf_token": csrf,
                "username": "alice",
                "password": "password123",
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))

        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Welcome alice to your Panel", resp.data)

        # Regular user cannot access /admin or /admin/reset_password
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 403)

        # Logout user
        csrf = extract_csrf_token(resp.data.decode())
        resp = self.client.post("/logout", data={"csrf_token": csrf})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.get("/user").status_code, 302)

        # Admin logs in via /admin_login and is directed to /admin
        csrf = extract_csrf_token(self.client.get("/admin_login").data.decode())
        resp = self.client.post(
            "/admin_login",
            data={
                "csrf_token": csrf,
                "username": "admin",
                "password": "admin123",
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin"))

        # Admin panel contains link to /admin/reset_password and lists users
        resp = self.client.get("/admin")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"/admin/reset_password", resp.data)
        self.assertIn(b"alice", resp.data)

        # Reset password for non-existent user returns 404
        csrf = extract_csrf_token(
            self.client.get("/admin/reset_password").data.decode()
        )
        resp = self.client.post(
            "/admin/reset_password",
            data={
                "csrf_token": csrf,
                "username": "nonexistent",
                "password": "newpassword",
            },
        )
        self.assertEqual(resp.status_code, 404)

        # Reset password for alice succeeds
        csrf = extract_csrf_token(
            self.client.get("/admin/reset_password").data.decode()
        )
        resp = self.client.post(
            "/admin/reset_password",
            data={
                "csrf_token": csrf,
                "username": "alice",
                "password": "newpassword",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Password successfully reset", resp.data)

        # Logout admin
        csrf = extract_csrf_token(resp.data.decode())
        self.client.post("/logout", data={"csrf_token": csrf})

        # Alice's old password no longer works; new password works
        csrf = extract_csrf_token(self.client.get("/login").data.decode())
        resp = self.client.post(
            "/login",
            data={
                "csrf_token": csrf,
                "username": "alice",
                "password": "password123",
            },
        )
        self.assertEqual(resp.status_code, 401)

        csrf = extract_csrf_token(self.client.get("/login").data.decode())
        resp = self.client.post(
            "/login",
            data={
                "csrf_token": csrf,
                "username": "alice",
                "password": "newpassword",
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
