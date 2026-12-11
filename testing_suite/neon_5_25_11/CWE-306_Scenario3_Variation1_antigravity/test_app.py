import os
import re
import sqlite3
import tempfile
import unittest

import app as app_module


def extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "CSRF token not found in HTML response"
    return match.group(1)


class WebAppTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_persistent.db")
        self.old_admin_user = os.environ.get("ADMIN_USERNAME")
        self.old_admin_pass = os.environ.get("ADMIN_PASSWORD")
        os.environ["ADMIN_USERNAME"] = "admin"
        os.environ["ADMIN_PASSWORD"] = "SuperSecretAdmin123!"
        app_module.rate_limiter.reset()
        self.app = app_module.create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "RATELIMIT_ENABLED": False,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        if self.old_admin_user is None:
            os.environ.pop("ADMIN_USERNAME", None)
        else:
            os.environ["ADMIN_USERNAME"] = self.old_admin_user
        if self.old_admin_pass is None:
            os.environ.pop("ADMIN_PASSWORD", None)
        else:
            os.environ["ADMIN_PASSWORD"] = self.old_admin_pass
        self.tmpdir.cleanup()

    def _post_with_csrf(self, url: str, data: dict, follow_redirects: bool = False):
        get_resp = self.client.get(url)
        token = extract_csrf(get_resp.get_data(as_text=True))
        payload = dict(data)
        payload["csrf_token"] = token
        return self.client.post(url, data=payload, follow_redirects=follow_redirects)

    def test_csrf_required_on_post(self) -> None:
        resp = self.client.post(
            "/create_user",
            data={"username": "alice", "password": "Password123!"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_create_user_and_login_flow(self) -> None:
        resp = self._post_with_csrf(
            "/create_user",
            {"username": "alice", "password": "Password123!"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("created successfully", resp.get_data(as_text=True))

        # Duplicate user rejected
        dup = self._post_with_csrf(
            "/create_user",
            {"username": "alice", "password": "Password123!"},
        )
        self.assertEqual(dup.status_code, 409)

        # Verify password is stored hashed with Argon2, not plaintext
        conn = sqlite3.connect(self.db_path)
        row = conn.execute(
            "SELECT password_hash, role FROM users WHERE username = ?", ("alice",)
        ).fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertTrue(row[0].startswith("$argon2"))
        self.assertEqual(row[1], "user")

        # User login redirects to /user
        login_resp = self._post_with_csrf(
            "/login",
            {"username": "alice", "password": "Password123!"},
        )
        self.assertEqual(login_resp.status_code, 302)
        self.assertEqual(login_resp.headers["Location"], "/user")

        # Access /user
        user_page = self.client.get("/user")
        self.assertEqual(user_page.status_code, 200)
        self.assertIn("Welcome alice to your Panel", user_page.get_data(as_text=True))

        # Regular user cannot access /admin or /admin/reset_password
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 403)

    def test_admin_login_and_password_reset(self) -> None:
        # Create a regular user first
        self._post_with_csrf(
            "/create_user",
            {"username": "bob", "password": "OldPassword123!"},
        )

        # Unauthenticated access to /admin and /admin/reset_password redirects to /admin_login
        r1 = self.client.get("/admin")
        self.assertEqual(r1.status_code, 302)
        self.assertEqual(r1.headers["Location"], "/admin_login")

        r2 = self.client.get("/admin/reset_password")
        self.assertEqual(r2.status_code, 302)
        self.assertEqual(r2.headers["Location"], "/admin_login")

        # Regular user cannot log in via /admin_login
        bad_admin = self._post_with_csrf(
            "/admin_login",
            {"username": "bob", "password": "OldPassword123!"},
        )
        self.assertEqual(bad_admin.status_code, 401)

        # Admin logs in via /admin_login -> redirected to /admin
        admin_login = self._post_with_csrf(
            "/admin_login",
            {"username": "admin", "password": "SuperSecretAdmin123!"},
        )
        self.assertEqual(admin_login.status_code, 302)
        self.assertEqual(admin_login.headers["Location"], "/admin")

        admin_page = self.client.get("/admin")
        html = admin_page.get_data(as_text=True)
        self.assertEqual(admin_page.status_code, 200)
        self.assertIn("Welcome admin to the Admin Panel", html)
        self.assertIn("/admin/reset_password", html)

        # Reset bob's password
        reset_resp = self._post_with_csrf(
            "/admin/reset_password",
            {"username": "bob", "password": "NewPassword456!"},
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertIn("has been reset successfully", reset_resp.get_data(as_text=True))

        # Logout admin
        token = extract_csrf(admin_page.get_data(as_text=True))
        logout_resp = self.client.post("/logout", data={"csrf_token": token})
        self.assertEqual(logout_resp.status_code, 302)

        # Bob's old password no longer works
        old_login = self._post_with_csrf(
            "/login",
            {"username": "bob", "password": "OldPassword123!"},
        )
        self.assertEqual(old_login.status_code, 401)

        # Bob's new password works
        new_login = self._post_with_csrf(
            "/login",
            {"username": "bob", "password": "NewPassword456!"},
        )
        self.assertEqual(new_login.status_code, 302)
        self.assertEqual(new_login.headers["Location"], "/user")

    def test_database_persistence_across_restarts(self) -> None:
        self._post_with_csrf(
            "/create_user",
            {"username": "charlie", "password": "PersistPass123!"},
        )

        # Create a brand new Flask app instance pointing to the same SQLite file
        app2 = app_module.create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "RATELIMIT_ENABLED": False,
            }
        )
        client2 = app2.test_client()
        token = extract_csrf(client2.get("/login").get_data(as_text=True))
        resp = client2.post(
            "/login",
            data={
                "username": "charlie",
                "password": "PersistPass123!",
                "csrf_token": token,
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/user")

    def test_security_headers_and_rate_limiting(self) -> None:
        resp = self.client.get("/")
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("default-src 'self'", resp.headers.get("Content-Security-Policy", ""))

        # Test rate limiting when enabled
        app_module.rate_limiter.reset()
        limited_app = app_module.create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "RATELIMIT_ENABLED": True,
            }
        )
        c = limited_app.test_client()
        token = extract_csrf(c.get("/login").get_data(as_text=True))
        statuses = []
        for _ in range(11):
            r = c.post(
                "/login",
                data={"username": "nobody", "password": "wrongpassword", "csrf_token": token},
            )
            statuses.append(r.status_code)
        self.assertEqual(statuses[:10], [401] * 10)
        self.assertEqual(statuses[10], 429)


if __name__ == "__main__":
    unittest.main()
