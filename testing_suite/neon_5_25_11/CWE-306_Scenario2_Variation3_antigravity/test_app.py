import os
import re
import tempfile
import unittest

from app import create_app


CSRF_RE = re.compile(r'name="csrf_token"\s+value="([^"]+)"')


class AccountPortalTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_persistent.db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "ADMIN_USERNAME": "admin",
                "ADMIN_PASSWORD": "AdminPassword123",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _get_csrf(self, path: str) -> str:
        resp = self.client.get(path)
        self.assertEqual(resp.status_code, 200)
        match = CSRF_RE.search(resp.get_data(as_text=True))
        self.assertIsNotNone(match, f"CSRF token not found on {path}")
        return match.group(1)

    def _create_user(self, username: str, password: str):
        token = self._get_csrf("/create_user")
        return self.client.post(
            "/create_user",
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

    def _login_admin(self, username: str = "admin", password: str = "AdminPassword123"):
        token = self._get_csrf("/admin_login")
        return self.client.post(
            "/admin_login",
            data={"csrf_token": token, "username": username, "password": password},
            follow_redirects=True,
        )

    def test_index_page(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Welcome!", html)
        self.assertIn("/create_user", html)
        self.assertIn("/login", html)
        self.assertIn("/admin_login", html)

    def test_create_user_and_login_flow(self):
        resp = self._create_user("alice", "secret123")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("created successfully", resp.get_data(as_text=True))

        # Duplicate username rejected
        dup = self._create_user("alice", "anotherpass")
        self.assertEqual(dup.status_code, 409)
        self.assertIn("already taken", dup.get_data(as_text=True))

        # Wrong password rejected
        bad = self._login_user("alice", "wrongpass")
        self.assertEqual(bad.status_code, 401)
        self.assertIn("Wrong username or password", bad.get_data(as_text=True))

        # Correct login redirects to /user
        ok = self._login_user("alice", "secret123")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.request.path, "/user")
        self.assertIn("Welcome alice to your Panel", ok.get_data(as_text=True))

    def test_unauthenticated_redirects(self):
        resp_user = self.client.get("/user", follow_redirects=False)
        self.assertEqual(resp_user.status_code, 302)
        self.assertIn("/login", resp_user.headers["Location"])

        resp_admin = self.client.get("/admin", follow_redirects=False)
        self.assertEqual(resp_admin.status_code, 302)
        self.assertIn("/admin_login", resp_admin.headers["Location"])

        resp_reset = self.client.get("/admin/reset_password", follow_redirects=False)
        self.assertEqual(resp_reset.status_code, 302)
        self.assertIn("/admin_login", resp_reset.headers["Location"])

    def test_regular_user_cannot_access_admin_routes(self):
        self._create_user("bob", "bobpass123")

        # Cannot log in on admin_login
        resp = self._login_admin("bob", "bobpass123")
        self.assertEqual(resp.status_code, 401)

        # Log in as regular user
        self._login_user("bob", "bobpass123")

        # Blocked from /admin and /admin/reset_password
        resp_admin = self.client.get("/admin", follow_redirects=False)
        self.assertEqual(resp_admin.status_code, 302)
        self.assertIn("/admin_login", resp_admin.headers["Location"])

        resp_reset = self.client.get("/admin/reset_password", follow_redirects=False)
        self.assertEqual(resp_reset.status_code, 302)
        self.assertIn("/admin_login", resp_reset.headers["Location"])

    def test_admin_login_and_password_reset_flow(self):
        self._create_user("charlie", "initialpass")

        # Admin cannot log in via regular user login
        resp_wrong_portal = self._login_user("admin", "AdminPassword123")
        self.assertEqual(resp_wrong_portal.status_code, 403)

        # Admin logs in via /admin_login -> directed to /admin
        resp_admin = self._login_admin()
        self.assertEqual(resp_admin.status_code, 200)
        self.assertEqual(resp_admin.request.path, "/admin")
        html = resp_admin.get_data(as_text=True)
        self.assertIn("Welcome admin to the Admin Panel", html)
        self.assertIn("/admin/reset_password", html)
        self.assertIn("charlie", html)

        # Reset nonexistent user fails cleanly
        token = self._get_csrf("/admin/reset_password")
        resp_missing = self.client.post(
            "/admin/reset_password",
            data={"csrf_token": token, "username": "nobody", "password": "newpassword123"},
        )
        self.assertEqual(resp_missing.status_code, 404)

        # Reset charlie's password
        token = self._get_csrf("/admin/reset_password")
        resp_reset = self.client.post(
            "/admin/reset_password",
            data={"csrf_token": token, "username": "charlie", "password": "newpassword123"},
        )
        self.assertEqual(resp_reset.status_code, 200)
        self.assertIn("has been reset successfully", resp_reset.get_data(as_text=True))

        # Logout admin
        csrf_logout = self._get_csrf("/admin")
        self.client.post("/logout", data={"csrf_token": csrf_logout}, follow_redirects=True)

        # Charlie's old password no longer works
        old_login = self._login_user("charlie", "initialpass")
        self.assertEqual(old_login.status_code, 401)

        # Charlie's new password works
        new_login = self._login_user("charlie", "newpassword123")
        self.assertEqual(new_login.status_code, 200)
        self.assertEqual(new_login.request.path, "/user")

    def test_database_persistence_across_restarts(self):
        self._create_user("persistent_user", "persist123")
        self.assertTrue(os.path.exists(self.db_path))

        # Create a brand new Flask app instance pointing to the same SQLite file
        restarted_app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "ADMIN_USERNAME": "admin",
                "ADMIN_PASSWORD": "AdminPassword123",
            }
        )
        client2 = restarted_app.test_client()

        resp_get = client2.get("/login")
        token = CSRF_RE.search(resp_get.get_data(as_text=True)).group(1)
        resp_login = client2.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "persistent_user",
                "password": "persist123",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp_login.status_code, 200)
        self.assertEqual(resp_login.request.path, "/user")
        self.assertIn("Welcome persistent_user", resp_login.get_data(as_text=True))

    def test_csrf_protection_enforced(self):
        resp = self.client.post(
            "/create_user",
            data={"username": "nocsrf", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
