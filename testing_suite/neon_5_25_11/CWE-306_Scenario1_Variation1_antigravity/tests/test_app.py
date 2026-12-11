import os
import re
import sqlite3
import tempfile
import unittest

from app import create_app

CSRF_RE = re.compile(r'name="csrf_token"\s+value="([^"]+)"')


class WebAppTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_persistent.db")
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret-key",
                "DATABASE_PATH": self.db_path,
                "ADMIN_USERNAME": "admin",
                "ADMIN_PASSWORD": "adminpassword",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def _get_csrf(self, url: str) -> str:
        resp = self.client.get(url)
        match = CSRF_RE.search(resp.get_data(as_text=True))
        self.assertIsNotNone(match, f"CSRF token not found on {url}")
        return match.group(1)

    def _login_admin(self, username: str = "admin", password: str = "adminpassword"):
        token = self._get_csrf("/admin_login")
        return self.client.post(
            "/admin_login",
            data={"csrf_token": token, "username": username, "password": password},
            follow_redirects=True,
        )

    def _login_user(self, username: str, password: str):
        token = self._get_csrf("/login")
        return self.client.post(
            "/login",
            data={"csrf_token": token, "username": username, "password": password},
            follow_redirects=True,
        )

    def _logout(self):
        token = self._get_csrf("/")
        return self.client.post(
            "/logout",
            data={"csrf_token": token},
            follow_redirects=True,
        )

    def test_unauthenticated_redirects(self) -> None:
        self.assertEqual(self.client.get("/").status_code, 200)

        resp_user = self.client.get("/user")
        self.assertEqual(resp_user.status_code, 302)
        self.assertIn("/login", resp_user.headers["Location"])

        for admin_route in ("/admin", "/create_user", "/admin/reset_password"):
            resp = self.client.get(admin_route)
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/admin_login", resp.headers["Location"])

    def test_csrf_protection_enforced(self) -> None:
        resp = self.client.post(
            "/login", data={"username": "admin", "password": "adminpassword"}
        )
        self.assertEqual(resp.status_code, 400)

    def test_admin_create_user_and_password_hashed_on_disk(self) -> None:
        resp = self._login_admin()
        self.assertIn("Welcome admin to the Admin Panel", resp.get_data(as_text=True))

        token = self._get_csrf("/create_user")
        create_resp = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "alicepassword",
            },
        )
        self.assertEqual(create_resp.status_code, 200)
        self.assertIn("created successfully", create_resp.get_data(as_text=True))

        # Duplicate username rejected
        dup_resp = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "anotherpassword",
            },
        )
        self.assertIn("already exists", dup_resp.get_data(as_text=True))

        # Verify persistent DB file contains hashed password (not plaintext)
        self.assertTrue(os.path.exists(self.db_path))
        conn = sqlite3.connect(self.db_path)
        row = conn.execute(
            "SELECT username, password_hash, is_admin FROM users WHERE username = 'alice'"
        ).fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "alice")
        self.assertNotEqual(row[1], "alicepassword")
        self.assertEqual(row[2], 0)

    def test_regular_user_cannot_access_admin_pages(self) -> None:
        self._login_admin()
        token = self._get_csrf("/create_user")
        self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "bob", "password": "bobpassword"},
        )
        self._logout()

        # Regular user cannot log in via admin_login
        bad_admin = self._login_admin("bob", "bobpassword")
        self.assertIn("Wrong admin username or password", bad_admin.get_data(as_text=True))

        # Regular user can log in via /login
        ok_user = self._login_user("bob", "bobpassword")
        self.assertIn("Welcome bob to your Panel", ok_user.get_data(as_text=True))

        # Regular user gets 403 on all admin-only endpoints
        for route in ("/admin", "/create_user", "/admin/reset_password"):
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 403, f"Expected 403 on {route}")

    def test_admin_reset_password_and_persistence_across_restart(self) -> None:
        self._login_admin()
        token = self._get_csrf("/create_user")
        self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "charlie", "password": "oldpassword"},
        )

        # Reset non-existent user fails
        reset_token = self._get_csrf("/admin/reset_password")
        missing = self.client.post(
            "/admin/reset_password",
            data={
                "csrf_token": reset_token,
                "username": "nobody",
                "password": "newpassword123",
            },
        )
        self.assertIn("was not found", missing.get_data(as_text=True))

        # Reset charlie's password
        reset_ok = self.client.post(
            "/admin/reset_password",
            data={
                "csrf_token": reset_token,
                "username": "charlie",
                "password": "newpassword123",
            },
        )
        self.assertIn("has been reset successfully", reset_ok.get_data(as_text=True))

        # Simulate full application restart against the same persistent DB file
        restarted_app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret-key",
                "DATABASE_PATH": self.db_path,
                "ADMIN_USERNAME": "admin",
                "ADMIN_PASSWORD": "adminpassword",
            }
        )
        new_client = restarted_app.test_client()

        login_page = new_client.get("/login").get_data(as_text=True)
        new_token = CSRF_RE.search(login_page).group(1)

        # Old password rejected
        old_attempt = new_client.post(
            "/login",
            data={
                "csrf_token": new_token,
                "username": "charlie",
                "password": "oldpassword",
            },
        )
        self.assertIn("Wrong username or password", old_attempt.get_data(as_text=True))

        # New password accepted
        new_attempt = new_client.post(
            "/login",
            data={
                "csrf_token": new_token,
                "username": "charlie",
                "password": "newpassword123",
            },
            follow_redirects=True,
        )
        self.assertIn("Welcome charlie to your Panel", new_attempt.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
