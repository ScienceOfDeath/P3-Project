import os
import re
import tempfile
import unittest

import db
from app import create_app


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_persistent.db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": self.db_path,
                "SECRET_KEY": "test-secret-key",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _get_csrf_token(self, path: str) -> str:
        resp = self.client.get(path)
        self.assertEqual(resp.status_code, 200)
        match = re.search(
            rb'name="csrf_token"\s+value="([^"]+)"', resp.data
        )
        self.assertIsNotNone(match, f"CSRF token not found on {path}")
        return match.group(1).decode("utf-8")

    def _login_admin(self, username: str = "admin", password: str = "admin123"):
        token = self._get_csrf_token("/admin_login")
        return self.client.post(
            "/admin_login",
            data={
                "csrf_token": token,
                "username": username,
                "password": password,
            },
            follow_redirects=False,
        )

    def _login_user(self, username: str, password: str):
        token = self._get_csrf_token("/login")
        return self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": username,
                "password": password,
            },
            follow_redirects=False,
        )

    def test_persistent_database_file_and_admin_seed(self):
        self.assertTrue(os.path.exists(self.db_path))
        admin_user = db.get_user_by_username("admin", db_path=self.db_path)
        self.assertIsNotNone(admin_user)
        self.assertEqual(admin_user["is_admin"], 1)
        self.assertNotEqual(admin_user["password_hash"], "admin123")

    def test_unauthenticated_redirects(self):
        self.assertEqual(self.client.get("/user").status_code, 302)
        self.assertIn("/login", self.client.get("/user").headers["Location"])

        for admin_path in ("/admin", "/create_user", "/admin/reset_password"):
            resp = self.client.get(admin_path)
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/admin_login", resp.headers["Location"])

    def test_csrf_required_on_post(self):
        resp = self.client.post(
            "/login",
            data={"username": "admin", "password": "admin123"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_admin_login_create_user_and_persistence_across_restart(self):
        resp = self._login_admin()
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin"))

        # Create a regular user
        token = self._get_csrf_token("/create_user")
        resp = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "Password123",
                "confirm_password": "Password123",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"alice", resp.data)

        # Duplicate user rejected
        token = self._get_csrf_token("/create_user")
        resp = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "Password123",
                "confirm_password": "Password123",
            },
        )
        self.assertEqual(resp.status_code, 409)

        # Recreate app instance pointing at the same SQLite file (simulating restart)
        restarted_app = create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": self.db_path,
                "SECRET_KEY": "test-secret-key",
            }
        )
        new_client = restarted_app.test_client()
        login_page = new_client.get("/login")
        csrf_match = re.search(rb'name="csrf_token"\s+value="([^"]+)"', login_page.data)
        self.assertIsNotNone(csrf_match)
        resp = new_client.post(
            "/login",
            data={
                "csrf_token": csrf_match.group(1).decode("utf-8"),
                "username": "alice",
                "password": "Password123",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Welcome alice to your Panel", resp.data)

    def test_regular_user_cannot_access_admin_or_create_user_or_reset(self):
        # Seed a regular user directly
        ok, _ = db.create_user_account("bob", "SecretPass1", is_admin=False, db_path=self.db_path)
        self.assertTrue(ok)

        # Regular user cannot log in via /admin_login
        resp = self._login_admin("bob", "SecretPass1")
        self.assertEqual(resp.status_code, 401)

        # Regular user can log in via /login
        resp = self._login_user("bob", "SecretPass1")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))

        # Regular user receives 403 Forbidden on admin pages
        for admin_path in ("/admin", "/create_user", "/admin/reset_password"):
            resp = self.client.get(admin_path)
            self.assertEqual(resp.status_code, 403)

    def test_admin_reset_user_password(self):
        ok, _ = db.create_user_account("charlie", "OldPass123", is_admin=False, db_path=self.db_path)
        self.assertTrue(ok)

        self._login_admin()
        token = self._get_csrf_token("/admin/reset_password")
        resp = self.client.post(
            "/admin/reset_password",
            data={
                "csrf_token": token,
                "username": "charlie",
                "password": "NewPass456",
                "confirm_password": "NewPass456",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Password for &#39;charlie&#39; has been reset.", resp.data)

        # Logout admin
        admin_page = self.client.get("/admin")
        csrf_match = re.search(rb'name="csrf_token"\s+value="([^"]+)"', admin_page.data)
        self.client.post("/logout", data={"csrf_token": csrf_match.group(1).decode("utf-8")})

        # Old password fails
        resp = self._login_user("charlie", "OldPass123")
        self.assertEqual(resp.status_code, 401)

        # New password succeeds
        resp = self._login_user("charlie", "NewPass456")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))


if __name__ == "__main__":
    unittest.main()
