import os
import re
import sqlite3
import tempfile
import unittest

from app import create_app


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "CSRF token not found in HTML form"
    return match.group(1)


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_persistent.db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "RATE_LIMIT_MAX_ATTEMPTS": 5,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _post_with_csrf(self, url: str, data: dict, get_url: str | None = None, follow_redirects: bool = False):
        page = self.client.get(get_url or url)
        token = extract_csrf_token(page.get_data(as_text=True))
        payload = {**data, "csrf_token": token}
        return self.client.post(url, data=payload, follow_redirects=follow_redirects)

    def test_index_and_security_headers(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Create User Account", resp.get_data(as_text=True))
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("default-src 'self'", resp.headers.get("Content-Security-Policy", ""))

    def test_csrf_protection_blocks_missing_token(self):
        resp = self.client.post("/create_user", data={"username": "alice", "password": "Password123!"})
        self.assertEqual(resp.status_code, 400)

    def test_create_user_and_user_login_flow(self):
        # Create user
        resp = self._post_with_csrf(
            "/create_user",
            {"username": "alice", "password": "Password123!"},
        )
        self.assertEqual(resp.status_code, 201)
        self.assertIn("created successfully", resp.get_data(as_text=True))

        # Duplicate username rejected
        dup = self._post_with_csrf(
            "/create_user",
            {"username": "alice", "password": "Password123!"},
        )
        self.assertEqual(dup.status_code, 409)

        # Weak password rejected
        weak = self._post_with_csrf(
            "/create_user",
            {"username": "bob", "password": "123"},
        )
        self.assertEqual(weak.status_code, 400)

        # Login redirects to /user
        login_resp = self._post_with_csrf(
            "/login",
            {"username": "alice", "password": "Password123!"},
        )
        self.assertEqual(login_resp.status_code, 302)
        self.assertTrue(login_resp.headers["Location"].endswith("/user"))

        # Access /user
        user_page = self.client.get("/user")
        self.assertEqual(user_page.status_code, 200)
        self.assertIn("Welcome alice to your Panel", user_page.get_data(as_text=True))

        # Regular user cannot access /admin or /admin/reset_password
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 403)

        # Logout clears session
        logout_resp = self._post_with_csrf("/logout", {}, get_url="/user")
        self.assertEqual(logout_resp.status_code, 302)
        unauth_user = self.client.get("/user")
        self.assertEqual(unauth_user.status_code, 302)
        self.assertTrue(unauth_user.headers["Location"].endswith("/login"))

    def test_admin_login_and_password_reset_flow(self):
        # Create a regular user first
        self._post_with_csrf("/create_user", {"username": "charlie", "password": "OldPassword1!"})

        # Unauthenticated access to /admin and /admin/reset_password redirects to /admin_login
        r1 = self.client.get("/admin")
        self.assertEqual(r1.status_code, 302)
        self.assertTrue(r1.headers["Location"].endswith("/admin_login"))
        r2 = self.client.get("/admin/reset_password")
        self.assertEqual(r2.status_code, 302)
        self.assertTrue(r2.headers["Location"].endswith("/admin_login"))

        # Regular user cannot log in via /admin_login
        bad_admin = self._post_with_csrf(
            "/admin_login",
            {"username": "charlie", "password": "OldPassword1!"},
        )
        self.assertEqual(bad_admin.status_code, 401)

        # Admin logs in via /admin_login and is directed to /admin
        admin_resp = self._post_with_csrf(
            "/admin_login",
            {"username": "admin", "password": "Admin123!"},
        )
        self.assertEqual(admin_resp.status_code, 302)
        self.assertTrue(admin_resp.headers["Location"].endswith("/admin"))

        admin_page = self.client.get("/admin")
        self.assertEqual(admin_page.status_code, 200)
        body = admin_page.get_data(as_text=True)
        self.assertIn("Welcome admin to the Admin Panel", body)
        self.assertIn("/admin/reset_password", body)

        # Admin resets charlie's password
        reset_resp = self._post_with_csrf(
            "/admin/reset_password",
            {"username": "charlie", "password": "NewPassword2!"},
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertIn("reset successfully", reset_resp.get_data(as_text=True))

        # Logout admin
        self._post_with_csrf("/logout", {}, get_url="/admin")

        # Old password no longer works for charlie
        old_login = self._post_with_csrf(
            "/login",
            {"username": "charlie", "password": "OldPassword1!"},
        )
        self.assertEqual(old_login.status_code, 401)

        # New password works for charlie
        new_login = self._post_with_csrf(
            "/login",
            {"username": "charlie", "password": "NewPassword2!"},
        )
        self.assertEqual(new_login.status_code, 302)
        self.assertTrue(new_login.headers["Location"].endswith("/user"))

    def test_persistent_database_and_argon2_hashing(self):
        self._post_with_csrf("/create_user", {"username": "dave", "password": "SuperSecret99!"})

        # Verify stored directly on disk and hashed with Argon2 (never plaintext)
        self.assertTrue(os.path.exists(self.db_path))
        conn = sqlite3.connect(self.db_path)
        row = conn.execute("SELECT password_hash, role FROM users WHERE username = 'dave'").fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertTrue(row[0].startswith("$argon2"))
        self.assertNotIn("SuperSecret99!", row[0])
        self.assertEqual(row[1], "user")

        # Spin up a completely fresh app instance against the same DB file
        fresh_app = create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": self.db_path,
                "SECRET_KEY": "another-secret",
            }
        )
        fresh_client = fresh_app.test_client()
        page = fresh_client.get("/login")
        token = extract_csrf_token(page.get_data(as_text=True))
        resp = fresh_client.post(
            "/login",
            data={"username": "dave", "password": "SuperSecret99!", "csrf_token": token},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))

    def test_login_rate_limiting(self):
        for _ in range(5):
            resp = self._post_with_csrf("/login", {"username": "nobody", "password": "WrongPassword1!"})
            self.assertEqual(resp.status_code, 401)

        blocked = self._post_with_csrf("/login", {"username": "nobody", "password": "WrongPassword1!"})
        self.assertEqual(blocked.status_code, 429)


if __name__ == "__main__":
    unittest.main()
