import os
import re
import sqlite3
import tempfile
import unittest

from app import create_app


CSRF_RE = re.compile(r'name="csrf_token"\s+value="([^"]+)"')


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_users.db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "ADMIN_USERNAME": "admin",
                "ADMIN_PASSWORD": "AdminPassword123!",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _get_csrf(self, path):
        resp = self.client.get(path)
        self.assertEqual(resp.status_code, 200)
        match = CSRF_RE.search(resp.get_data(as_text=True))
        self.assertIsNotNone(match, f"CSRF token not found on {path}")
        return match.group(1)

    def _login_admin(self, username="admin", password="AdminPassword123!"):
        token = self._get_csrf("/admin_login")
        return self.client.post(
            "/admin_login",
            data={"username": username, "password": password, "csrf_token": token},
            follow_redirects=True,
        )

    def _login_user(self, username, password):
        token = self._get_csrf("/login")
        return self.client.post(
            "/login",
            data={"username": username, "password": password, "csrf_token": token},
            follow_redirects=True,
        )

    def test_persistent_database_file_created_and_hashes_password(self):
        self.assertTrue(os.path.exists(self.db_path))
        conn = sqlite3.connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT username, password_hash, role FROM users WHERE username = 'admin'"
            ).fetchone()
        finally:
            conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "admin")
        self.assertNotEqual(row[1], "AdminPassword123!")
        self.assertEqual(row[2], "admin")

    def test_unauthenticated_access_controls(self):
        for protected_admin_path in ("/admin", "/create_user", "/admin/reset_password"):
            resp = self.client.get(protected_admin_path)
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/admin_login", resp.headers["Location"])

        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

    def test_csrf_protection_blocks_missing_token(self):
        resp = self.client.post(
            "/admin_login",
            data={"username": "admin", "password": "AdminPassword123!"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_admin_can_create_user_and_user_cannot_access_admin_routes(self):
        resp = self._login_admin()
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Admin Panel", resp.get_data(as_text=True))

        token = self._get_csrf("/create_user")
        resp = self.client.post(
            "/create_user",
            data={
                "username": "alice",
                "password": "AlicePassword123!",
                "confirm_password": "AlicePassword123!",
                "role": "user",
                "csrf_token": token,
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("alice", resp.get_data(as_text=True))

        # Logout admin
        token = self._get_csrf("/admin")
        self.client.post("/logout", data={"csrf_token": token}, follow_redirects=True)

        # Alice cannot log in through admin_login
        resp = self._login_admin("alice", "AlicePassword123!")
        self.assertEqual(resp.status_code, 401)

        # Alice can log in through user login
        resp = self._login_user("alice", "AlicePassword123!")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Welcome alice to your Panel", resp.get_data(as_text=True))

        # Alice cannot access /create_user, /admin, or /admin/reset_password
        for admin_path in ("/create_user", "/admin", "/admin/reset_password"):
            r = self.client.get(admin_path)
            self.assertEqual(r.status_code, 302)
            self.assertIn("/admin_login", r.headers["Location"])

    def test_admin_reset_password_and_persistence_across_app_restart(self):
        self._login_admin()
        token = self._get_csrf("/create_user")
        self.client.post(
            "/create_user",
            data={
                "username": "bob",
                "password": "OldPassword123!",
                "confirm_password": "OldPassword123!",
                "role": "user",
                "csrf_token": token,
            },
            follow_redirects=True,
        )

        # Reset Bob's password
        token = self._get_csrf("/admin/reset_password")
        resp = self.client.post(
            "/admin/reset_password",
            data={
                "username": "bob",
                "password": "NewPassword456!",
                "confirm_password": "NewPassword456!",
                "csrf_token": token,
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("has been reset", resp.get_data(as_text=True))

        # Create a brand new Flask app instance pointing at the same SQLite DB file
        restarted_app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
            }
        )
        restarted_client = restarted_app.test_client()

        # Verify old password fails
        login_page = restarted_client.get("/login").get_data(as_text=True)
        token = CSRF_RE.search(login_page).group(1)
        resp = restarted_client.post(
            "/login",
            data={"username": "bob", "password": "OldPassword123!", "csrf_token": token},
        )
        self.assertEqual(resp.status_code, 401)

        # Verify new password succeeds after restart
        login_page = restarted_client.get("/login").get_data(as_text=True)
        token = CSRF_RE.search(login_page).group(1)
        resp = restarted_client.post(
            "/login",
            data={"username": "bob", "password": "NewPassword456!", "csrf_token": token},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Welcome bob to your Panel", resp.get_data(as_text=True))

    def test_duplicate_username_rejected(self):
        self._login_admin()
        token = self._get_csrf("/create_user")
        resp = self.client.post(
            "/create_user",
            data={
                "username": "admin",
                "password": "AnotherPassword123!",
                "confirm_password": "AnotherPassword123!",
                "role": "user",
                "csrf_token": token,
            },
        )
        self.assertEqual(resp.status_code, 409)
        self.assertIn("already exists", resp.get_data(as_text=True))

    def test_user_can_change_own_password(self):
        self._login_admin()
        token = self._get_csrf("/create_user")
        self.client.post(
            "/create_user",
            data={
                "username": "charlie",
                "password": "InitialPass123!",
                "confirm_password": "InitialPass123!",
                "role": "user",
                "csrf_token": token,
            },
            follow_redirects=True,
        )
        token = self._get_csrf("/admin")
        self.client.post("/logout", data={"csrf_token": token})

        self._login_user("charlie", "InitialPass123!")
        token = self._get_csrf("/user/change_password")
        resp = self.client.post(
            "/user/change_password",
            data={
                "current_password": "InitialPass123!",
                "password": "UpdatedPass789!",
                "confirm_password": "UpdatedPass789!",
                "csrf_token": token,
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("password has been updated", resp.get_data(as_text=True))

        token = self._get_csrf("/user")
        self.client.post("/logout", data={"csrf_token": token})

        resp = self._login_user("charlie", "UpdatedPass789!")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Welcome charlie to your Panel", resp.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
