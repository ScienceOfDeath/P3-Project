import os
import re
import tempfile
import unittest

from app import User, create_app, db


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found in HTML response")
    return match.group(1)


class WebAppTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_persistent.db")
        self.app = self._make_app()
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.tmpdir.cleanup()

    def _make_app(self, extra_config: dict | None = None):
        config = {
            "TESTING": True,
            "SECRET_KEY": "test-secret-key-for-unit-tests",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{self.db_path}",
            "ADMIN_USERNAME": "admin",
            "ADMIN_PASSWORD": "AdminStrongPassword123!",
            "RATELIMIT_ENABLED": False,
        }
        if extra_config:
            config.update(extra_config)
        return create_app(config)

    def _post_with_csrf(self, url: str, data: dict, get_url: str | None = None, follow_redirects: bool = False):
        page = self.client.get(get_url or url)
        token = extract_csrf_token(page.get_data(as_text=True))
        payload = {**data, "csrf_token": token}
        return self.client.post(url, data=payload, follow_redirects=follow_redirects)

    def test_index_and_security_headers(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("/create_user", body)
        self.assertIn("/login", body)
        self.assertIn("/admin_login", body)
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("default-src 'self'", resp.headers.get("Content-Security-Policy", ""))

    def test_create_user_and_login_flow(self):
        # Create user
        resp = self._post_with_csrf(
            "/create_user",
            {
                "username": "alice_01",
                "password": "StrongPassword123!",
                "confirm_password": "StrongPassword123!",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.location.endswith("/login"))

        # Verify password is stored hashed (Argon2) in DB, never plaintext
        with self.app.app_context():
            alice = User.query.filter_by(username="alice_01").first()
            self.assertIsNotNone(alice)
            self.assertEqual(alice.role, "user")
            self.assertNotEqual(alice.password_hash, "StrongPassword123!")
            self.assertTrue(alice.password_hash.startswith("$argon2"))

        # Duplicate username rejected
        dup = self._post_with_csrf(
            "/create_user",
            {
                "username": "alice_01",
                "password": "AnotherPassword123!",
                "confirm_password": "AnotherPassword123!",
            },
        )
        self.assertEqual(dup.status_code, 409)

        # Wrong password rejected
        bad_login = self._post_with_csrf(
            "/login",
            {"username": "alice_01", "password": "WrongPassword!"},
        )
        self.assertEqual(bad_login.status_code, 401)

        # Correct login directs to /user
        ok_login = self._post_with_csrf(
            "/login",
            {"username": "alice_01", "password": "StrongPassword123!"},
            follow_redirects=False,
        )
        self.assertEqual(ok_login.status_code, 302)
        self.assertTrue(ok_login.location.endswith("/user"))

        user_page = self.client.get("/user")
        self.assertEqual(user_page.status_code, 200)
        self.assertIn("Welcome alice_01 to your Panel", user_page.get_data(as_text=True))

        # Regular user cannot access /admin or /admin/reset_password
        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 302)

        # Logout clears session
        logout_resp = self._post_with_csrf("/logout", {}, get_url="/user")
        self.assertEqual(logout_resp.status_code, 302)
        self.assertEqual(self.client.get("/user").status_code, 302)

    def test_admin_login_and_password_reset_flow(self):
        # Create a regular user first
        self._post_with_csrf(
            "/create_user",
            {
                "username": "bob_user",
                "password": "OldPassword123!",
                "confirm_password": "OldPassword123!",
            },
        )

        # Regular user cannot log in via /admin_login
        non_admin = self._post_with_csrf(
            "/admin_login",
            {"username": "bob_user", "password": "OldPassword123!"},
        )
        self.assertEqual(non_admin.status_code, 401)

        # Admin cannot log in via /login (user login)
        admin_on_user_login = self._post_with_csrf(
            "/login",
            {"username": "admin", "password": "AdminStrongPassword123!"},
        )
        self.assertEqual(admin_on_user_login.status_code, 401)

        # Admin logs in via /admin_login and is directed to /admin
        admin_login = self._post_with_csrf(
            "/admin_login",
            {"username": "admin", "password": "AdminStrongPassword123!"},
        )
        self.assertEqual(admin_login.status_code, 302)
        self.assertTrue(admin_login.location.endswith("/admin"))

        admin_page = self.client.get("/admin")
        self.assertEqual(admin_page.status_code, 200)
        admin_html = admin_page.get_data(as_text=True)
        self.assertIn("Welcome admin to the Admin Panel", admin_html)
        self.assertIn("/admin/reset_password", admin_html)

        # Admin resets bob_user's password
        reset_resp = self._post_with_csrf(
            "/admin/reset_password",
            {"username": "bob_user", "password": "NewResetPassword456!"},
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertIn("has been reset successfully", reset_resp.get_data(as_text=True))

        # Admin cannot reset an admin account via the user reset panel
        admin_reset_attempt = self._post_with_csrf(
            "/admin/reset_password",
            {"username": "admin", "password": "AnotherPassword789!"},
        )
        self.assertEqual(admin_reset_attempt.status_code, 403)

        # Non-existent user returns 404
        missing_resp = self._post_with_csrf(
            "/admin/reset_password",
            {"username": "nobody_here", "password": "AnotherPassword789!"},
        )
        self.assertEqual(missing_resp.status_code, 404)

        # Logout admin, then verify bob_user's old password fails and new password works
        self._post_with_csrf("/logout", {}, get_url="/admin")

        old_pw_login = self._post_with_csrf(
            "/login",
            {"username": "bob_user", "password": "OldPassword123!"},
        )
        self.assertEqual(old_pw_login.status_code, 401)

        new_pw_login = self._post_with_csrf(
            "/login",
            {"username": "bob_user", "password": "NewResetPassword456!"},
        )
        self.assertEqual(new_pw_login.status_code, 302)
        self.assertTrue(new_pw_login.location.endswith("/user"))

    def test_database_persistence_across_app_restart(self):
        # Create user in first app instance
        resp = self._post_with_csrf(
            "/create_user",
            {
                "username": "persistent_user",
                "password": "PersistPassword123!",
                "confirm_password": "PersistPassword123!",
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(os.path.exists(self.db_path))
        self.assertGreater(os.path.getsize(self.db_path), 0)

        # Dispose first app engine and spin up a brand new app instance on the same DB file
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()

        second_app = self._make_app()
        second_client = second_app.test_client()
        try:
            login_page = second_client.get("/login")
            token = extract_csrf_token(login_page.get_data(as_text=True))
            login_resp = second_client.post(
                "/login",
                data={
                    "username": "persistent_user",
                    "password": "PersistPassword123!",
                    "csrf_token": token,
                },
            )
            self.assertEqual(login_resp.status_code, 302)
            self.assertTrue(login_resp.location.endswith("/user"))
        finally:
            with second_app.app_context():
                db.session.remove()
                db.engine.dispose()

    def test_csrf_protection_blocks_missing_token(self):
        resp = self.client.post(
            "/login",
            data={"username": "alice_01", "password": "StrongPassword123!"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_rate_limiting_blocks_excessive_attempts(self):
        limited_app = self._make_app(
            {
                "RATELIMIT_ENABLED": True,
                "RATELIMIT_MAX_REQUESTS": 2,
                "RATELIMIT_WINDOW_SECONDS": 60,
            }
        )
        client = limited_app.test_client()
        try:
            page = client.get("/login")
            token = extract_csrf_token(page.get_data(as_text=True))
            for expected_status in (401, 401, 429):
                resp = client.post(
                    "/login",
                    data={"username": "no_such_user", "password": "wrongpassword", "csrf_token": token},
                )
                self.assertEqual(resp.status_code, expected_status)
        finally:
            with limited_app.app_context():
                db.session.remove()
                db.engine.dispose()


if __name__ == "__main__":
    unittest.main()
