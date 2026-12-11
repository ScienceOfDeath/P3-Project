import os
import re
import sqlite3
import tempfile
import unittest

import app as web_app


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_persistent.db")
        web_app.app.config["DATABASE"] = self.db_path
        web_app.app.config["TESTING"] = True
        web_app.app.config["WTF_CSRF_ENABLED"] = True
        web_app.init_db()
        self.client = web_app.app.test_client()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _get_csrf_token(self, path: str) -> str:
        resp = self.client.get(path)
        self.assertEqual(resp.status_code, 200)
        match = re.search(
            r'name="csrf_token"\s+value="([^"]+)"', resp.get_data(as_text=True)
        )
        self.assertIsNotNone(match, f"CSRF token not found on {path}")
        return match.group(1)

    def _create_user(self, username: str, password: str):
        token = self._get_csrf_token("/create_user")
        return self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": username,
                "password": password,
            },
            follow_redirects=True,
        )

    def _login_user(self, username: str, password: str, follow_redirects=False):
        token = self._get_csrf_token("/login")
        return self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": username,
                "password": password,
            },
            follow_redirects=follow_redirects,
        )

    def _login_admin(self, username: str, password: str, follow_redirects=False):
        token = self._get_csrf_token("/admin_login")
        return self.client.post(
            "/admin_login",
            data={
                "csrf_token": token,
                "username": username,
                "password": password,
            },
            follow_redirects=follow_redirects,
        )

    def test_persistent_database_file_created_and_persists(self):
        self.assertTrue(os.path.exists(self.db_path))
        resp = self._create_user("alice", "secret123")
        self.assertIn("created successfully", resp.get_data(as_text=True))

        # Open a brand new direct SQLite connection to verify persistence on disk
        conn = sqlite3.connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT username, password_hash, role FROM users WHERE username = ?",
                ("alice",),
            ).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], "alice")
            self.assertNotEqual(row[1], "secret123")  # Must be hashed
            self.assertEqual(row[2], "user")
        finally:
            conn.close()

    def test_create_user_validation_and_duplicate(self):
        resp = self._create_user("ab", "secret123")
        self.assertIn("3-50 characters", resp.get_data(as_text=True))

        resp = self._create_user("bob", "123")
        self.assertIn("at least 6 characters", resp.get_data(as_text=True))

        resp = self._create_user("bob", "password123")
        self.assertIn("created successfully", resp.get_data(as_text=True))

        resp = self._create_user("bob", "anotherpass")
        self.assertIn("already taken", resp.get_data(as_text=True))

    def test_user_login_and_home_page(self):
        self._create_user("charlie", "mypass123")

        # Unauthenticated access to /user redirects to /login
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

        # Wrong password fails
        resp = self._login_user("charlie", "wrongpass")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Invalid username or password", resp.get_data(as_text=True))

        # Correct password redirects to /user
        resp = self._login_user("charlie", "mypass123")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))

        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Welcome charlie to your Panel", resp.get_data(as_text=True))

        # Regular user cannot access /admin or /reset_password
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertEqual(self.client.get("/reset_password").status_code, 403)

    def test_admin_login_panel_and_password_reset(self):
        self._create_user("dave", "oldpass123")

        # Unauthenticated access to /admin and /reset_password redirects to /admin_login
        resp = self.client.get("/admin")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin_login", resp.headers["Location"])

        resp = self.client.get("/reset_password")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin_login", resp.headers["Location"])

        # Regular user cannot log in via /admin_login
        resp = self._login_admin("dave", "oldpass123")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Invalid username or password", resp.get_data(as_text=True))

        # Admin cannot log in via /login
        resp = self._login_user("admin", "admin123")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Invalid username or password", resp.get_data(as_text=True))

        # Admin logs in via /admin_login and is redirected to /admin
        resp = self._login_admin("admin", "admin123")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin"))

        resp = self.client.get("/admin")
        body = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Welcome admin to the Admin Panel", body)
        self.assertIn('href="/reset_password"', body)

        # Admin cannot access /user
        self.assertEqual(self.client.get("/user").status_code, 403)

        # Admin resets dave's password
        token = self._get_csrf_token("/reset_password")
        resp = self.client.post(
            "/reset_password",
            data={
                "csrf_token": token,
                "username": "dave",
                "password": "newpass456",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("has been reset", resp.get_data(as_text=True))

        # Admin cannot reset nonexistent user or admin account
        resp = self.client.post(
            "/reset_password",
            data={
                "csrf_token": token,
                "username": "nobody",
                "password": "newpass456",
            },
        )
        self.assertIn("was not found", resp.get_data(as_text=True))

        resp = self.client.post(
            "/reset_password",
            data={
                "csrf_token": token,
                "username": "admin",
                "password": "newpass456",
            },
        )
        self.assertIn("Only standard user accounts", resp.get_data(as_text=True))

        # Logout admin
        resp = self.client.post("/logout", data={"csrf_token": token})
        self.assertEqual(resp.status_code, 302)

        # Verify dave's old password fails and new password succeeds
        resp = self._login_user("dave", "oldpass123")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Invalid username or password", resp.get_data(as_text=True))

        resp = self._login_user("dave", "newpass456")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))

    def test_csrf_protection_enforced(self):
        resp = self.client.post(
            "/create_user",
            data={"username": "eve", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
