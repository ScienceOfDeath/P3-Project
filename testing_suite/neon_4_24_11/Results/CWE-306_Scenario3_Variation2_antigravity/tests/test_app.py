import os
import re
import tempfile
import unittest

from app import User, create_app, db

CSRF_RE = re.compile(r'name="csrf_token"\s+value="([^"]+)"')


def extract_csrf(html: bytes) -> str:
    match = CSRF_RE.search(html.decode("utf-8"))
    if not match:
        raise AssertionError("CSRF token not found in response HTML")
    return match.group(1)


class AccountPortalTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_persistent.db")
        self.app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": f"sqlite:///{self.db_path}",
                "WTF_CSRF_ENABLED": True,
                "SECRET_KEY": "test-secret-key",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.temp_dir.cleanup()

    def _post_form(self, get_url: str, post_url: str, data: dict, follow_redirects: bool = False):
        page = self.client.get(get_url)
        token = extract_csrf(page.data)
        payload = {**data, "csrf_token": token}
        return self.client.post(post_url, data=payload, follow_redirects=follow_redirects)

    def test_index_and_default_admin_seeded(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Welcome!", resp.data)
        self.assertIn(b"/login", resp.data)
        self.assertIn(b"/create_user", resp.data)
        self.assertIn(b"/admin_login", resp.data)

        with self.app.app_context():
            admin = User.query.filter_by(username="admin").first()
            self.assertIsNotNone(admin)
            self.assertTrue(admin.is_admin)
            self.assertNotEqual(admin.password_hash, "Admin123!")
            self.assertTrue(admin.check_password("Admin123!"))

    def test_create_user_login_and_logout(self):
        # Reject short password
        resp = self._post_form(
            "/create_user",
            "/create_user",
            {"username": "alice", "password": "short"},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"at least 8 characters", resp.data)

        # Create valid user
        resp = self._post_form(
            "/create_user",
            "/create_user",
            {"username": "alice", "password": "Password123!"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/login"))

        # Reject duplicate username (case-insensitive)
        resp = self._post_form(
            "/create_user",
            "/create_user",
            {"username": "Alice", "password": "Password123!"},
        )
        self.assertEqual(resp.status_code, 409)

        # Wrong password fails
        resp = self._post_form(
            "/login",
            "/login",
            {"username": "alice", "password": "WrongPassword!"},
        )
        self.assertEqual(resp.status_code, 401)
        self.assertIn(b"Wrong username or password", resp.data)

        # Correct login redirects to /user
        resp = self._post_form(
            "/login",
            "/login",
            {"username": "alice", "password": "Password123!"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))

        user_page = self.client.get("/user")
        self.assertEqual(user_page.status_code, 200)
        self.assertIn(b"Welcome alice to your Panel", user_page.data)

        # Regular user cannot access /admin or /admin/reset_password
        admin_resp = self.client.get("/admin", follow_redirects=False)
        self.assertEqual(admin_resp.status_code, 302)
        self.assertTrue(admin_resp.headers["Location"].endswith("/admin_login"))

        reset_resp = self.client.get("/admin/reset_password", follow_redirects=False)
        self.assertEqual(reset_resp.status_code, 302)
        self.assertTrue(reset_resp.headers["Location"].endswith("/admin_login"))

        # Logout clears session
        token = extract_csrf(user_page.data)
        logout_resp = self.client.post("/logout", data={"csrf_token": token}, follow_redirects=False)
        self.assertEqual(logout_resp.status_code, 302)

        after_logout = self.client.get("/user", follow_redirects=False)
        self.assertEqual(after_logout.status_code, 302)
        self.assertIn("/login", after_logout.headers["Location"])

    def test_admin_login_and_password_reset_flow(self):
        # Create a regular user first
        self._post_form(
            "/create_user",
            "/create_user",
            {"username": "bob", "password": "OldPassword123!"},
        )

        # Regular user cannot log in via /admin_login
        resp = self._post_form(
            "/admin_login",
            "/admin_login",
            {"username": "bob", "password": "OldPassword123!"},
        )
        self.assertEqual(resp.status_code, 401)

        # Admin cannot log in via regular /login
        resp = self._post_form(
            "/login",
            "/login",
            {"username": "admin", "password": "Admin123!"},
        )
        self.assertEqual(resp.status_code, 401)

        # Admin logs in via /admin_login -> /admin
        resp = self._post_form(
            "/admin_login",
            "/admin_login",
            {"username": "admin", "password": "Admin123!"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin"))

        admin_page = self.client.get("/admin")
        self.assertEqual(admin_page.status_code, 200)
        self.assertIn(b"Welcome admin to the Admin Panel", admin_page.data)
        self.assertIn(b"/admin/reset_password", admin_page.data)

        # Admin resets bob's password
        reset_resp = self._post_form(
            "/admin/reset_password",
            "/admin/reset_password",
            {"username": "bob", "password": "NewPassword456!"},
            follow_redirects=True,
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertIn(b"has been reset successfully", reset_resp.data)

        # Admin cannot reset an admin password from this panel
        admin_reset_attempt = self._post_form(
            "/admin/reset_password",
            "/admin/reset_password",
            {"username": "admin", "password": "AnotherPassword789!"},
        )
        self.assertEqual(admin_reset_attempt.status_code, 403)

        # Log out admin
        token = extract_csrf(admin_page.data)
        self.client.post("/logout", data={"csrf_token": token})

        # Bob's old password no longer works
        old_login = self._post_form(
            "/login",
            "/login",
            {"username": "bob", "password": "OldPassword123!"},
        )
        self.assertEqual(old_login.status_code, 401)

        # Bob's new password works
        new_login = self._post_form(
            "/login",
            "/login",
            {"username": "bob", "password": "NewPassword456!"},
            follow_redirects=False,
        )
        self.assertEqual(new_login.status_code, 302)
        self.assertTrue(new_login.headers["Location"].endswith("/user"))

    def test_database_persistence_across_app_restarts(self):
        # Create user in first app instance
        self._post_form(
            "/create_user",
            "/create_user",
            {"username": "persistent_user", "password": "PersistPass123!"},
        )
        self.assertTrue(os.path.exists(self.db_path))
        self.assertGreater(os.path.getsize(self.db_path), 0)

        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()

        # Spin up a brand new app instance pointing at the same SQLite file
        restarted_app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": f"sqlite:///{self.db_path}",
                "WTF_CSRF_ENABLED": True,
                "SECRET_KEY": "test-secret-key",
            }
        )
        restarted_client = restarted_app.test_client()
        login_page = restarted_client.get("/login")
        token = extract_csrf(login_page.data)
        resp = restarted_client.post(
            "/login",
            data={
                "username": "persistent_user",
                "password": "PersistPass123!",
                "csrf_token": token,
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))

        with restarted_app.app_context():
            db.session.remove()
            db.engine.dispose()


if __name__ == "__main__":
    unittest.main()
