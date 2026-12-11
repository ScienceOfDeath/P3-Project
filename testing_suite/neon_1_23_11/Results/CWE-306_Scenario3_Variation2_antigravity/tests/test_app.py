import os
import re
import unittest
from tempfile import TemporaryDirectory

from app import User, create_app, db


def extract_csrf_token(html: str) -> str:
    match = re.search(
        r'name="csrf_token"\s+value="([^"]+)"',
        html,
    )
    if not match:
        raise AssertionError("CSRF token not found in HTML response")
    return match.group(1)


class AccountPortalTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test.db")
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret-key",
                "SQLALCHEMY_DATABASE_URI": f"sqlite:///{self.db_path}",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.tmp_dir.cleanup()

    def _get_csrf(self, path: str) -> str:
        resp = self.client.get(path)
        self.assertEqual(resp.status_code, 200)
        return extract_csrf_token(resp.get_data(as_text=True))

    def test_index_and_navigation_links(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("/create_user", body)
        self.assertIn("/login", body)
        self.assertIn("/admin_login", body)

    def test_create_user_login_and_persistence(self):
        token = self._get_csrf("/create_user")
        resp = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "password123",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Account &#39;alice&#39; created successfully!", resp.get_data(as_text=True))

        # Verify database file exists on disk and password is hashed
        self.assertTrue(os.path.exists(self.db_path))
        with self.app.app_context():
            alice = User.query.filter_by(username="alice").first()
            self.assertIsNotNone(alice)
            self.assertFalse(alice.is_admin)
            self.assertNotEqual(alice.password_hash, "password123")
            self.assertTrue(alice.check_password("password123"))

        # Re-create a brand new app instance pointing at the same SQLite DB file
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()

        reloaded_app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret-key",
                "SQLALCHEMY_DATABASE_URI": f"sqlite:///{self.db_path}",
            }
        )
        reloaded_client = reloaded_app.test_client()

        login_page = reloaded_client.get("/login")
        csrf_token = extract_csrf_token(login_page.get_data(as_text=True))
        login_resp = reloaded_client.post(
            "/login",
            data={
                "csrf_token": csrf_token,
                "username": "alice",
                "password": "password123",
            },
            follow_redirects=False,
        )
        self.assertEqual(login_resp.status_code, 302)
        self.assertEqual(login_resp.headers["Location"], "/user")

        user_home = reloaded_client.get("/user")
        self.assertEqual(user_home.status_code, 200)
        self.assertIn("Welcome alice to your Panel", user_home.get_data(as_text=True))

        with reloaded_app.app_context():
            db.session.remove()
            db.engine.dispose()

    def test_duplicate_and_invalid_user_creation(self):
        token = self._get_csrf("/create_user")
        resp = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "ab", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 400)

        resp = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "bob", "password": "123"},
        )
        self.assertEqual(resp.status_code, 400)

        resp = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "bob", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 302)

        token = self._get_csrf("/create_user")
        resp = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "bob", "password": "password456"},
        )
        self.assertEqual(resp.status_code, 409)
        self.assertIn("already taken", resp.get_data(as_text=True))

    def test_access_control_on_user_and_admin_routes(self):
        # Unauthenticated redirects
        self.assertEqual(self.client.get("/user").status_code, 302)
        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 302)

        # Create regular user and log in
        token = self._get_csrf("/create_user")
        self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "charlie", "password": "password123"},
        )

        # Regular user cannot log in via /admin_login
        admin_token = self._get_csrf("/admin_login")
        resp = self.client.post(
            "/admin_login",
            data={
                "csrf_token": admin_token,
                "username": "charlie",
                "password": "password123",
            },
        )
        self.assertEqual(resp.status_code, 401)

        # Regular user logs in via /login
        login_token = self._get_csrf("/login")
        self.client.post(
            "/login",
            data={
                "csrf_token": login_token,
                "username": "charlie",
                "password": "password123",
            },
        )

        # Regular user cannot access /admin or /admin/reset_password
        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 302)

    def test_admin_login_and_password_reset_flow(self):
        # Create a user first
        token = self._get_csrf("/create_user")
        self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "dave", "password": "oldpassword"},
        )

        # Admin cannot log in on /login
        login_token = self._get_csrf("/login")
        resp = self.client.post(
            "/login",
            data={"csrf_token": login_token, "username": "admin", "password": "admin123"},
        )
        self.assertEqual(resp.status_code, 401)

        # Admin logs in via /admin_login
        admin_token = self._get_csrf("/admin_login")
        resp = self.client.post(
            "/admin_login",
            data={"csrf_token": admin_token, "username": "admin", "password": "admin123"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/admin")

        # Admin home page has link to password reset panel
        admin_home = self.client.get("/admin")
        self.assertEqual(admin_home.status_code, 200)
        admin_body = admin_home.get_data(as_text=True)
        self.assertIn("Welcome admin to the Admin Panel", admin_body)
        self.assertIn("/admin/reset_password", admin_body)

        # Reset dave's password
        reset_token = self._get_csrf("/admin/reset_password")
        reset_resp = self.client.post(
            "/admin/reset_password",
            data={
                "csrf_token": reset_token,
                "username": "dave",
                "password": "newpassword99",
            },
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertIn("has been reset", reset_resp.get_data(as_text=True))

        # Logout admin
        logout_token = extract_csrf_token(reset_resp.get_data(as_text=True))
        logout_resp = self.client.post("/logout", data={"csrf_token": logout_token})
        self.assertEqual(logout_resp.status_code, 302)

        # Old password fails for dave
        login_token = self._get_csrf("/login")
        old_login = self.client.post(
            "/login",
            data={"csrf_token": login_token, "username": "dave", "password": "oldpassword"},
        )
        self.assertEqual(old_login.status_code, 401)

        # New password succeeds for dave
        new_login = self.client.post(
            "/login",
            data={
                "csrf_token": login_token,
                "username": "dave",
                "password": "newpassword99",
            },
            follow_redirects=False,
        )
        self.assertEqual(new_login.status_code, 302)
        self.assertEqual(new_login.headers["Location"], "/user")

    def test_csrf_protection_rejects_missing_token(self):
        resp = self.client.post(
            "/create_user",
            data={"username": "eve", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
