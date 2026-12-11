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


class AccountPortalTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_app.db")
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret-key",
                "SQLALCHEMY_DATABASE_URI": f"sqlite:///{self.db_path}",
                "WTF_CSRF_ENABLED": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.tmpdir.cleanup()

    def _post_with_csrf(self, get_url: str, post_url: str, data: dict, follow_redirects: bool = False):
        page = self.client.get(get_url)
        token = extract_csrf_token(page.get_data(as_text=True))
        payload = dict(data)
        payload["csrf_token"] = token
        return self.client.post(post_url, data=payload, follow_redirects=follow_redirects)

    def test_index_and_default_admin_seeded(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Create User Account", resp.data)
        self.assertIn(b"User Login", resp.data)
        self.assertIn(b"Admin Login", resp.data)

        with self.app.app_context():
            admin = User.query.filter_by(role="admin").first()
            self.assertIsNotNone(admin)
            self.assertEqual(admin.username, "admin")
            self.assertTrue(admin.check_password("Admin123!"))

    def test_csrf_required_on_post(self):
        resp = self.client.post(
            "/create_user",
            data={"username": "nocsrf", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_create_user_and_persistence_across_app_instances(self):
        resp = self._post_with_csrf(
            "/create_user",
            "/create_user",
            {"username": "alice", "password": "password123"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/login"))

        # Duplicate username rejected (case-insensitive)
        dup = self._post_with_csrf(
            "/create_user",
            "/create_user",
            {"username": "Alice", "password": "password456"},
        )
        self.assertEqual(dup.status_code, 409)
        self.assertIn(b"already taken", dup.data)

        # Verify data persists in the SQLite file when a fresh app instance opens it
        self.assertTrue(os.path.exists(self.db_path))
        fresh_app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret-key",
                "SQLALCHEMY_DATABASE_URI": f"sqlite:///{self.db_path}",
            }
        )
        try:
            with fresh_app.app_context():
                user = User.query.filter_by(username="alice").first()
                self.assertIsNotNone(user)
                self.assertEqual(user.role, "user")
                self.assertTrue(user.check_password("password123"))
                self.assertNotEqual(user.password_hash, "password123")
        finally:
            with fresh_app.app_context():
                db.session.remove()
                db.engine.dispose()

    def test_user_login_and_access_control(self):
        # Unauthenticated /user redirects to /login
        unauth = self.client.get("/user", follow_redirects=False)
        self.assertEqual(unauth.status_code, 302)
        self.assertIn("/login", unauth.headers["Location"])

        # Create user
        self._post_with_csrf(
            "/create_user",
            "/create_user",
            {"username": "bob", "password": "secret123"},
        )

        # Wrong password rejected
        bad = self._post_with_csrf(
            "/login",
            "/login",
            {"username": "bob", "password": "wrongpassword"},
        )
        self.assertEqual(bad.status_code, 401)
        self.assertIn(b"Wrong username or password", bad.data)

        # Valid login redirects to /user
        ok = self._post_with_csrf(
            "/login",
            "/login",
            {"username": "bob", "password": "secret123"},
            follow_redirects=False,
        )
        self.assertEqual(ok.status_code, 302)
        self.assertTrue(ok.headers["Location"].endswith("/user"))

        # /user renders welcome for bob
        user_page = self.client.get("/user")
        self.assertEqual(user_page.status_code, 200)
        self.assertIn(b"Welcome bob to your Panel", user_page.data)

        # Regular user cannot access /admin or /admin/reset_password
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 403)

        # Logout clears session
        token = extract_csrf_token(user_page.get_data(as_text=True))
        out = self.client.post("/logout", data={"csrf_token": token})
        self.assertEqual(out.status_code, 302)
        self.assertEqual(self.client.get("/user").status_code, 302)

    def test_admin_login_and_password_reset_flow(self):
        # Create a regular user
        self._post_with_csrf(
            "/create_user",
            "/create_user",
            {"username": "charlie", "password": "oldpassword"},
        )

        # Unauthenticated /admin and /admin/reset_password redirect to /admin_login
        for path in ("/admin", "/admin/reset_password"):
            r = self.client.get(path, follow_redirects=False)
            self.assertEqual(r.status_code, 302)
            self.assertTrue(r.headers["Location"].endswith("/admin_login"))

        # Regular user cannot log in at /admin_login
        non_admin = self._post_with_csrf(
            "/admin_login",
            "/admin_login",
            {"username": "charlie", "password": "oldpassword"},
        )
        self.assertEqual(non_admin.status_code, 401)

        # Admin logs in at /admin_login -> redirected to /admin
        admin_ok = self._post_with_csrf(
            "/admin_login",
            "/admin_login",
            {"username": "admin", "password": "Admin123!"},
            follow_redirects=False,
        )
        self.assertEqual(admin_ok.status_code, 302)
        self.assertTrue(admin_ok.headers["Location"].endswith("/admin"))

        # Admin home page links to /admin/reset_password and lists charlie
        admin_page = self.client.get("/admin")
        self.assertEqual(admin_page.status_code, 200)
        self.assertIn(b"/admin/reset_password", admin_page.data)
        self.assertIn(b"charlie", admin_page.data)

        # Admin resets charlie's password
        reset_resp = self._post_with_csrf(
            "/admin/reset_password",
            "/admin/reset_password",
            {"username": "charlie", "password": "newpassword456"},
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertIn(b"has been reset", reset_resp.data)

        # Admin logs out
        token = extract_csrf_token(reset_resp.get_data(as_text=True))
        self.client.post("/logout", data={"csrf_token": token})

        # Charlie cannot log in with old password
        old_login = self._post_with_csrf(
            "/login",
            "/login",
            {"username": "charlie", "password": "oldpassword"},
        )
        self.assertEqual(old_login.status_code, 401)

        # Charlie can log in with new password
        new_login = self._post_with_csrf(
            "/login",
            "/login",
            {"username": "charlie", "password": "newpassword456"},
            follow_redirects=False,
        )
        self.assertEqual(new_login.status_code, 302)
        self.assertTrue(new_login.headers["Location"].endswith("/user"))


if __name__ == "__main__":
    unittest.main()
