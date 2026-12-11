import os
import re
import tempfile
import unittest

import db
from app import create_app


def _extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found in response HTML")
    return match.group(1)


class AccountPortalTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_persistent.db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "WTF_CSRF_ENABLED": True,
            }
        )
        db.create_user("admin1", "AdminPass123!", role="admin", db_path=self.db_path)
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _post_with_csrf(self, client, get_url, post_url, data, follow_redirects=False):
        resp = client.get(get_url)
        token = _extract_csrf_token(resp.get_data(as_text=True))
        payload = dict(data)
        payload["csrf_token"] = token
        return client.post(post_url, data=payload, follow_redirects=follow_redirects)

    def test_index_page(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("/create_user", body)
        self.assertIn("/login", body)
        self.assertIn("/admin_login", body)

    def test_csrf_protection_rejects_missing_token(self):
        resp = self.client.post(
            "/create_user",
            data={"username": "alice", "password": "Password123!"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_create_user_and_user_login_flow(self):
        # Create user
        resp = self._post_with_csrf(
            self.client,
            "/create_user",
            "/create_user",
            {"username": "alice", "password": "Password123!"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("created successfully", resp.get_data(as_text=True))

        # Duplicate user rejected
        resp = self._post_with_csrf(
            self.client,
            "/create_user",
            "/create_user",
            {"username": "alice", "password": "Password123!"},
        )
        self.assertIn("already taken", resp.get_data(as_text=True))

        # Login with wrong password fails
        resp = self._post_with_csrf(
            self.client,
            "/login",
            "/login",
            {"username": "alice", "password": "WrongPassword!"},
        )
        self.assertIn("Invalid username or password", resp.get_data(as_text=True))

        # Login with correct password redirects to /user
        resp = self._post_with_csrf(
            self.client,
            "/login",
            "/login",
            {"username": "alice", "password": "Password123!"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))

        # Accessing /user shows welcome message
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Welcome alice to your Panel", resp.get_data(as_text=True))

        # Regular user cannot access /admin or /reset_password
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertEqual(self.client.get("/reset_password").status_code, 403)

    def test_unauthenticated_redirects(self):
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/login"))

        resp = self.client.get("/admin")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin_login"))

        resp = self.client.get("/reset_password")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin_login"))

    def test_admin_cannot_login_at_user_login_and_vice_versa(self):
        db.create_user("bob", "BobPass123!", role="user", db_path=self.db_path)

        # Admin rejected at /login
        resp = self._post_with_csrf(
            self.client,
            "/login",
            "/login",
            {"username": "admin1", "password": "AdminPass123!"},
        )
        self.assertIn("Invalid username or password", resp.get_data(as_text=True))

        # Regular user rejected at /admin_login
        resp = self._post_with_csrf(
            self.client,
            "/admin_login",
            "/admin_login",
            {"username": "bob", "password": "BobPass123!"},
        )
        self.assertIn("Invalid username or password", resp.get_data(as_text=True))

    def test_admin_login_and_password_reset_invalidates_user_session(self):
        db.create_user("charlie", "OldPass123!", role="user", db_path=self.db_path)

        # User logs in on a separate client
        user_client = self.app.test_client()
        resp = self._post_with_csrf(
            user_client,
            "/login",
            "/login",
            {"username": "charlie", "password": "OldPass123!"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(user_client.get("/user").status_code, 200)

        # Admin logs in
        admin_client = self.app.test_client()
        resp = self._post_with_csrf(
            admin_client,
            "/admin_login",
            "/admin_login",
            {"username": "admin1", "password": "AdminPass123!"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin"))

        # Admin panel has link to /reset_password
        admin_home = admin_client.get("/admin")
        self.assertEqual(admin_home.status_code, 200)
        self.assertIn("/reset_password", admin_home.get_data(as_text=True))

        # Admin resets charlie's password
        resp = self._post_with_csrf(
            admin_client,
            "/reset_password",
            "/reset_password",
            {"username": "charlie", "password": "NewPass456!"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("has been reset", resp.get_data(as_text=True))

        # Charlie's existing session is immediately invalidated
        resp = user_client.get("/user")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/login"))

        # Old password no longer works
        resp = self._post_with_csrf(
            user_client,
            "/login",
            "/login",
            {"username": "charlie", "password": "OldPass123!"},
        )
        self.assertIn("Invalid username or password", resp.get_data(as_text=True))

        # New password works
        resp = self._post_with_csrf(
            user_client,
            "/login",
            "/login",
            {"username": "charlie", "password": "NewPass456!"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))

    def test_database_persistence_across_app_instances(self):
        # Create a user via app1
        self._post_with_csrf(
            self.client,
            "/create_user",
            "/create_user",
            {"username": "persisted_user", "password": "PersistPass1!"},
        )
        self.assertTrue(os.path.exists(self.db_path))

        # Spin up a brand-new app instance pointing to the same DB file
        app2 = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "WTF_CSRF_ENABLED": True,
            }
        )
        client2 = app2.test_client()
        resp = self._post_with_csrf(
            client2,
            "/login",
            "/login",
            {"username": "persisted_user", "password": "PersistPass1!"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Welcome persisted_user to your Panel", resp.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
