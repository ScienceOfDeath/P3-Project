import os
import re
import sqlite3
import tempfile
import unittest

from app import create_app


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found in HTML response")
    return match.group(1)


class AccountPortalTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_persistent.db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _get_csrf(self, path: str) -> str:
        resp = self.client.get(path)
        self.assertEqual(resp.status_code, 200)
        return extract_csrf_token(resp.get_data(as_text=True))

    def test_database_is_persistent_on_disk_and_hashes_passwords(self):
        self.assertTrue(os.path.exists(self.db_path))

        token = self._get_csrf("/create_user")
        resp = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "alice", "password": "secret123"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)

        # Verify directly in SQLite file on disk that password is NOT stored in plaintext
        conn = sqlite3.connect(self.db_path)
        row = conn.execute(
            "SELECT username, password_hash, role FROM users WHERE username = 'alice'"
        ).fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "alice")
        self.assertNotEqual(row[1], "secret123")
        self.assertEqual(row[2], "user")

        # Recreate app against the same DB file to verify persistence across restarts
        app2 = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
            }
        )
        client2 = app2.test_client()
        login_page = client2.get("/login")
        csrf2 = extract_csrf_token(login_page.get_data(as_text=True))
        login_resp = client2.post(
            "/login",
            data={"csrf_token": csrf2, "username": "alice", "password": "secret123"},
            follow_redirects=False,
        )
        self.assertEqual(login_resp.status_code, 302)
        self.assertTrue(login_resp.headers["Location"].endswith("/user"))

    def test_create_user_validation_and_duplicate_rejection(self):
        token = self._get_csrf("/create_user")
        # Too short password
        resp = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "bob", "password": "123"},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("at least 6 characters", resp.get_data(as_text=True))

        # Valid creation
        resp = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "bob", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 302)

        # Duplicate username
        token = self._get_csrf("/create_user")
        resp = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "bob", "password": "password456"},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("already taken", resp.get_data(as_text=True))

    def test_user_login_and_access_control(self):
        # Unauthenticated /user redirects to /login
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/login"))

        # Create user and log in
        token = self._get_csrf("/create_user")
        self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "charlie", "password": "mypassword"},
        )

        token = self._get_csrf("/login")
        bad_resp = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "charlie", "password": "wrong"},
        )
        self.assertEqual(bad_resp.status_code, 401)

        ok_resp = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "charlie", "password": "mypassword"},
            follow_redirects=True,
        )
        self.assertEqual(ok_resp.status_code, 200)
        self.assertIn("Welcome charlie to your Panel", ok_resp.get_data(as_text=True))

        # Regular user cannot access /admin or /admin/reset_password
        admin_resp = self.client.get("/admin")
        self.assertEqual(admin_resp.status_code, 302)
        self.assertTrue(admin_resp.headers["Location"].endswith("/admin_login"))

        reset_resp = self.client.get("/admin/reset_password")
        self.assertEqual(reset_resp.status_code, 302)
        self.assertTrue(reset_resp.headers["Location"].endswith("/admin_login"))

        # Regular user cannot log in via /admin_login
        token = self._get_csrf("/admin_login")
        admin_login_resp = self.client.post(
            "/admin_login",
            data={"csrf_token": token, "username": "charlie", "password": "mypassword"},
        )
        self.assertEqual(admin_login_resp.status_code, 401)

    def test_admin_login_and_password_reset_flow(self):
        # Create a regular user
        token = self._get_csrf("/create_user")
        self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "dave", "password": "oldpassword"},
        )

        # Admin logs in via /admin_login
        token = self._get_csrf("/admin_login")
        resp = self.client.post(
            "/admin_login",
            data={"csrf_token": token, "username": "admin", "password": "Admin@12345"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Welcome admin to the Admin Panel", html)
        self.assertIn("/admin/reset_password", html)

        # Admin resets dave's password
        token = self._get_csrf("/admin/reset_password")
        reset_resp = self.client.post(
            "/admin/reset_password",
            data={"csrf_token": token, "username": "dave", "password": "newpassword123"},
            follow_redirects=True,
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertIn("has been reset successfully", reset_resp.get_data(as_text=True))

        # Admin logs out
        token = extract_csrf_token(reset_resp.get_data(as_text=True))
        self.client.post("/logout", data={"csrf_token": token})

        # Old password no longer works for dave
        token = self._get_csrf("/login")
        old_login = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "dave", "password": "oldpassword"},
        )
        self.assertEqual(old_login.status_code, 401)

        # New password works for dave
        new_login = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "dave", "password": "newpassword123"},
            follow_redirects=True,
        )
        self.assertEqual(new_login.status_code, 200)
        self.assertIn("Welcome dave to your Panel", new_login.get_data(as_text=True))

    def test_csrf_protection_rejects_missing_token(self):
        resp = self.client.post(
            "/create_user",
            data={"username": "eve", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
