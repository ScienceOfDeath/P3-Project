import os
import re
import tempfile
import unittest

import db
from app import create_app


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found in response HTML")
    return match.group(1)


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_persistent.db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key-for-unit-tests",
                "WTF_CSRF_ENABLED": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _post_with_csrf(self, url: str, data: dict, csrf_page_url: str | None = None):
        page = self.client.get(csrf_page_url or url)
        token = extract_csrf_token(page.get_data(as_text=True))
        payload = dict(data)
        payload["csrf_token"] = token
        return self.client.post(url, data=payload, follow_redirects=False)

    def _login_admin(self, username: str = "admin", password: str = "admin123"):
        return self._post_with_csrf(
            "/admin_login", {"username": username, "password": password}
        )

    def _login_user(self, username: str, password: str):
        return self._post_with_csrf(
            "/login", {"username": username, "password": password}
        )

    def test_persistent_database_file_created_and_seeded(self):
        self.assertTrue(os.path.exists(self.db_path))
        admin = db.get_user_by_username(self.db_path, "admin")
        self.assertIsNotNone(admin)
        self.assertEqual(admin["role"], "admin")
        # Password must be hashed, never stored in plaintext
        self.assertNotEqual(admin["password_hash"], "admin123")

    def test_unauthenticated_access_redirects(self):
        for route, expected_target in [
            ("/user", "/login"),
            ("/admin", "/admin_login"),
            ("/create_user", "/admin_login"),
            ("/admin/reset_password", "/admin_login"),
        ]:
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 302, f"Route {route} should redirect")
            self.assertIn(expected_target, resp.headers["Location"])

    def test_csrf_protection_rejects_missing_token(self):
        resp = self.client.post(
            "/admin_login", data={"username": "admin", "password": "admin123"}
        )
        self.assertEqual(resp.status_code, 400)

    def test_admin_login_create_user_and_user_login_flow(self):
        # Admin logs in
        resp = self._login_admin()
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin", resp.headers["Location"])

        # Admin creates a regular user
        resp = self._post_with_csrf(
            "/create_user",
            {"username": "alice", "password": "password123", "role": "user"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin", resp.headers["Location"])

        # Logout admin
        resp = self._post_with_csrf("/logout", {}, csrf_page_url="/admin")
        self.assertEqual(resp.status_code, 302)

        # Regular user cannot log in via /admin_login
        resp = self._login_admin("alice", "password123")
        self.assertEqual(resp.status_code, 401)

        # Regular user logs in via /login
        resp = self._login_user("alice", "password123")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/user", resp.headers["Location"])

        # User can access /user
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Welcome alice", resp.get_data(as_text=True))

        # User is forbidden (403) from admin routes
        for route in ["/admin", "/create_user", "/admin/reset_password"]:
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 403, f"User must not access {route}")

    def test_password_reset_and_session_invalidation(self):
        # Admin creates bob
        self._login_admin()
        self._post_with_csrf(
            "/create_user",
            {"username": "bob", "password": "oldpassword", "role": "user"},
        )

        # Second client logs in as bob
        bob_client = self.app.test_client()
        login_page = bob_client.get("/login")
        token = extract_csrf_token(login_page.get_data(as_text=True))
        resp = bob_client.post(
            "/login",
            data={"username": "bob", "password": "oldpassword", "csrf_token": token},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(bob_client.get("/user").status_code, 200)

        # Admin resets bob's password
        resp = self._post_with_csrf(
            "/admin/reset_password",
            {"username": "bob", "password": "newpassword123"},
        )
        self.assertEqual(resp.status_code, 302)

        # Bob's existing session is now invalidated
        self.assertEqual(bob_client.get("/user").status_code, 302)

        # Old password fails
        login_page = bob_client.get("/login")
        token = extract_csrf_token(login_page.get_data(as_text=True))
        resp = bob_client.post(
            "/login",
            data={"username": "bob", "password": "oldpassword", "csrf_token": token},
        )
        self.assertEqual(resp.status_code, 401)

        # New password succeeds
        login_page = bob_client.get("/login")
        token = extract_csrf_token(login_page.get_data(as_text=True))
        resp = bob_client.post(
            "/login",
            data={"username": "bob", "password": "newpassword123", "csrf_token": token},
        )
        self.assertEqual(resp.status_code, 302)

    def test_persistence_across_app_restarts(self):
        # Create user in first app instance
        self._login_admin()
        resp = self._post_with_csrf(
            "/create_user",
            {"username": "charlie", "password": "charliepass", "role": "user"},
        )
        self.assertEqual(resp.status_code, 302)

        # Spin up a brand new app instance pointing to the same database file
        restarted_app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key-for-unit-tests",
                "WTF_CSRF_ENABLED": True,
            }
        )
        client2 = restarted_app.test_client()
        page = client2.get("/login")
        token = extract_csrf_token(page.get_data(as_text=True))
        resp = client2.post(
            "/login",
            data={"username": "charlie", "password": "charliepass", "csrf_token": token},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/user", resp.headers["Location"])

    def test_validation_and_duplicate_user(self):
        self._login_admin()
        # Short password rejected
        resp = self._post_with_csrf(
            "/create_user",
            {"username": "dave", "password": "123", "role": "user"},
        )
        self.assertEqual(resp.status_code, 400)

        # Valid user created
        resp = self._post_with_csrf(
            "/create_user",
            {"username": "dave", "password": "password123", "role": "user"},
        )
        self.assertEqual(resp.status_code, 302)

        # Duplicate user rejected
        resp = self._post_with_csrf(
            "/create_user",
            {"username": "dave", "password": "password123", "role": "user"},
        )
        self.assertEqual(resp.status_code, 400)

        # Resetting non-existent user returns 404
        resp = self._post_with_csrf(
            "/admin/reset_password",
            {"username": "nonexistent", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 404)


if __name__ == "__main__":
    unittest.main()
