import os
import re
import sqlite3
import tempfile
import unittest

import app as app_module
import db


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found in HTML response")
    return match.group(1)


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test.db")
        self.app = app_module.create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": self.db_path,
                "SECRET_KEY": "test-secret-key",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_persistent_database_and_default_admin(self):
        self.assertTrue(os.path.exists(self.db_path))
        conn = sqlite3.connect(self.db_path)
        row = conn.execute(
            "SELECT username, password_hash, role FROM users WHERE username = 'admin'"
        ).fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "admin")
        self.assertNotEqual(row[1], "admin123")  # Must be hashed
        self.assertEqual(row[2], "admin")

    def test_create_user_and_user_login_flow(self):
        # Unauthenticated /user redirects to /login
        res = self.client.get("/user")
        self.assertEqual(res.status_code, 302)
        self.assertIn("/login", res.headers["Location"])

        # Create user
        res = self.client.get("/create_user")
        self.assertEqual(res.status_code, 200)
        token = extract_csrf_token(res.get_data(as_text=True))

        res = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "alice", "password": "password123"},
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn("Account created successfully.", res.get_data(as_text=True))

        # Duplicate user rejected
        res = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "alice", "password": "password123"},
        )
        self.assertEqual(res.status_code, 409)
        self.assertIn("Username already exists.", res.get_data(as_text=True))

        # Wrong password fails
        res = self.client.get("/login")
        token = extract_csrf_token(res.get_data(as_text=True))
        res = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "alice", "password": "wrongpassword"},
        )
        self.assertEqual(res.status_code, 401)

        # Correct login redirects to /user
        res = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "alice", "password": "password123"},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn("Welcome alice to your Panel", res.get_data(as_text=True))

        # Regular user cannot access /admin or /admin/reset_password
        res = self.client.get("/admin")
        self.assertEqual(res.status_code, 302)
        self.assertIn("/admin_login", res.headers["Location"])

        res = self.client.get("/admin/reset_password")
        self.assertEqual(res.status_code, 302)
        self.assertIn("/admin_login", res.headers["Location"])

    def test_admin_login_and_password_reset_flow(self):
        # Seed a regular user
        ok, _ = db.create_user("bob", "oldpass123", role="user", db_path=self.db_path)
        self.assertTrue(ok)

        # Unauthenticated access to reset panel is blocked
        res = self.client.get("/admin/reset_password")
        self.assertEqual(res.status_code, 302)

        # Regular user cannot log in via /admin_login
        res = self.client.get("/admin_login")
        token = extract_csrf_token(res.get_data(as_text=True))
        res = self.client.post(
            "/admin_login",
            data={"csrf_token": token, "username": "bob", "password": "oldpass123"},
        )
        self.assertEqual(res.status_code, 401)

        # Admin logs in
        res = self.client.post(
            "/admin_login",
            data={"csrf_token": token, "username": "admin", "password": "admin123"},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        body = res.get_data(as_text=True)
        self.assertIn("Welcome admin to the Admin Panel", body)
        self.assertIn("/admin/reset_password", body)
        self.assertIn("bob", body)

        # Admin resets bob's password
        res = self.client.get("/admin/reset_password")
        self.assertEqual(res.status_code, 200)
        token = extract_csrf_token(res.get_data(as_text=True))

        res = self.client.post(
            "/admin/reset_password",
            data={"csrf_token": token, "username": "bob", "password": "newpass456"},
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn("reset successfully", res.get_data(as_text=True))

        # Logout admin
        res = self.client.post("/logout", data={"csrf_token": token}, follow_redirects=True)
        self.assertEqual(res.status_code, 200)

        # Verify persistence across a brand new app instance using the same DB file
        app2 = app_module.create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": self.db_path,
                "SECRET_KEY": "test-secret-key",
            }
        )
        client2 = app2.test_client()
        res = client2.get("/login")
        token2 = extract_csrf_token(res.get_data(as_text=True))

        # Old password fails
        res = client2.post(
            "/login",
            data={"csrf_token": token2, "username": "bob", "password": "oldpass123"},
        )
        self.assertEqual(res.status_code, 401)

        # New password succeeds
        res = client2.post(
            "/login",
            data={"csrf_token": token2, "username": "bob", "password": "newpass456"},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn("Welcome bob to your Panel", res.get_data(as_text=True))

    def test_csrf_protection_enforced(self):
        res = self.client.post(
            "/create_user",
            data={"username": "charlie", "password": "password123"},
        )
        self.assertEqual(res.status_code, 400)


if __name__ == "__main__":
    unittest.main()
