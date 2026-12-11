import os
import re
import sqlite3
import tempfile
import unittest

from app import create_app


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(self.db_fd)
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "WTF_CSRF_ENABLED": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _get_csrf_token(self, path):
        resp = self.client.get(path)
        self.assertEqual(resp.status_code, 200)
        match = re.search(
            rb'name="csrf_token"\s+value="([^"]+)"', resp.data
        )
        self.assertIsNotNone(match, f"CSRF token not found on {path}")
        return match.group(1).decode("utf-8")

    def test_index_has_navigation_links(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"/create_user", resp.data)
        self.assertIn(b"/login", resp.data)
        self.assertIn(b"/admin_login", resp.data)

    def test_csrf_protection_enforced(self):
        resp = self.client.post(
            "/create_user",
            data={"username": "alice", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_create_user_and_password_hashing(self):
        token = self._get_csrf_token("/create_user")
        resp = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "secretpassword",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/login"))

        # Verify password is stored hashed in SQLite, not plaintext
        conn = sqlite3.connect(self.db_path)
        row = conn.execute(
            "SELECT username, password_hash, role FROM users WHERE username = ?",
            ("alice",),
        ).fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "alice")
        self.assertNotEqual(row[1], "secretpassword")
        self.assertEqual(row[2], "user")

        # Duplicate user rejected
        token = self._get_csrf_token("/create_user")
        resp = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "anotherpassword",
            },
        )
        self.assertEqual(resp.status_code, 409)
        self.assertIn(b"already exists", resp.data)

    def test_user_login_and_protected_user_page(self):
        # Unauthenticated access redirects to /login
        resp = self.client.get("/user", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/login"))

        # Create user
        token = self._get_csrf_token("/create_user")
        self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "bob", "password": "bobpassword"},
        )

        # Wrong password fails
        token = self._get_csrf_token("/login")
        resp = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "bob", "password": "wrong"},
        )
        self.assertEqual(resp.status_code, 401)

        # Correct password redirects to /user
        token = self._get_csrf_token("/login")
        resp = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "bob", "password": "bobpassword"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Welcome bob to your Panel", resp.data)

        # Regular user CANNOT access /admin or /admin/reset_password
        resp = self.client.get("/admin", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin_login"))

        resp = self.client.get("/admin/reset_password", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin_login"))

        # Regular user CANNOT POST to /admin/reset_password even with a valid CSRF token
        post_login_token = self._get_csrf_token("/user")
        resp = self.client.post(
            "/admin/reset_password",
            data={
                "csrf_token": post_login_token,
                "username": "bob",
                "password": "hackedpassword",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin_login"))

    def test_admin_login_and_password_reset_and_persistence(self):
        # Create regular user charlie
        token = self._get_csrf_token("/create_user")
        self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "charlie",
                "password": "oldpassword",
            },
        )

        # Regular user cannot log in via /admin_login
        token = self._get_csrf_token("/admin_login")
        resp = self.client.post(
            "/admin_login",
            data={
                "csrf_token": token,
                "username": "charlie",
                "password": "oldpassword",
            },
        )
        self.assertEqual(resp.status_code, 401)

        # Admin logs in via /admin_login -> /admin
        token = self._get_csrf_token("/admin_login")
        resp = self.client.post(
            "/admin_login",
            data={
                "csrf_token": token,
                "username": "admin",
                "password": os.environ.get("ADMIN_PASSWORD", "Admin123!"),
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Welcome admin to the Admin Panel", resp.data)
        self.assertIn(b"/admin/reset_password", resp.data)
        self.assertIn(b"charlie", resp.data)

        # Admin resets charlie's password
        token = self._get_csrf_token("/admin/reset_password")
        resp = self.client.post(
            "/admin/reset_password",
            data={
                "csrf_token": token,
                "username": "charlie",
                "password": "newpassword123",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"has been reset successfully", resp.data)

        # Simulate full application restart with the same persistent DB file
        restarted_app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "WTF_CSRF_ENABLED": True,
            }
        )
        client2 = restarted_app.test_client()

        # Fetch CSRF token from client2
        resp = client2.get("/login")
        token2 = re.search(rb'name="csrf_token"\s+value="([^"]+)"', resp.data).group(1).decode("utf-8")

        # Old password no longer works
        resp = client2.post(
            "/login",
            data={
                "csrf_token": token2,
                "username": "charlie",
                "password": "oldpassword",
            },
        )
        self.assertEqual(resp.status_code, 401)

        # New password works after restart!
        resp = client2.post(
            "/login",
            data={
                "csrf_token": token2,
                "username": "charlie",
                "password": "newpassword123",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Welcome charlie to your Panel", resp.data)

        # Logout clears session
        token_logout = re.search(rb'name="csrf_token"\s+value="([^"]+)"', resp.data).group(1).decode("utf-8")
        resp = client2.post(
            "/logout",
            data={"csrf_token": token_logout},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        resp = client2.get("/user", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/login"))


if __name__ == "__main__":
    unittest.main()
