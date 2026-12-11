import os
import re
import tempfile
import unittest

from app import create_app


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "CSRF token not found in response HTML"
    return match.group(1)


class AccountPortalTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_app.db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _post_with_csrf(self, get_url, post_url, data, follow_redirects=False):
        resp = self.client.get(get_url)
        token = extract_csrf_token(resp.get_data(as_text=True))
        payload = dict(data)
        payload["csrf_token"] = token
        return self.client.post(
            post_url, data=payload, follow_redirects=follow_redirects
        )

    def test_index_has_navigation_links(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("/create_user", body)
        self.assertIn("/login", body)
        self.assertIn("/admin_login", body)

    def test_protected_routes_require_auth(self):
        resp_user = self.client.get("/user")
        self.assertEqual(resp_user.status_code, 302)
        self.assertTrue(resp_user.headers["Location"].endswith("/login"))

        resp_admin = self.client.get("/admin")
        self.assertEqual(resp_admin.status_code, 302)
        self.assertTrue(resp_admin.headers["Location"].endswith("/admin_login"))

        resp_reset = self.client.get("/admin/reset_password")
        self.assertEqual(resp_reset.status_code, 302)
        self.assertTrue(resp_reset.headers["Location"].endswith("/admin_login"))

    def test_csrf_enforced_on_post(self):
        resp = self.client.post(
            "/create_user", data={"username": "alice", "password": "password123"}
        )
        self.assertEqual(resp.status_code, 400)

    def test_create_user_login_logout_and_persistence(self):
        # Create user
        resp = self._post_with_csrf(
            "/create_user",
            "/create_user",
            {"username": "alice", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("created successfully", resp.get_data(as_text=True))

        # Duplicate username rejected
        resp_dup = self._post_with_csrf(
            "/create_user",
            "/create_user",
            {"username": "alice", "password": "otherpassword"},
        )
        self.assertIn("already taken", resp_dup.get_data(as_text=True))

        # Wrong password rejected
        resp_bad = self._post_with_csrf(
            "/login",
            "/login",
            {"username": "alice", "password": "wrongpassword"},
        )
        self.assertIn("Invalid username or password", resp_bad.get_data(as_text=True))

        # Correct login redirects to /user
        resp_login = self._post_with_csrf(
            "/login",
            "/login",
            {"username": "alice", "password": "password123"},
        )
        self.assertEqual(resp_login.status_code, 302)
        self.assertTrue(resp_login.headers["Location"].endswith("/user"))

        resp_user = self.client.get("/user")
        self.assertEqual(resp_user.status_code, 200)
        self.assertIn("Welcome alice to your Panel", resp_user.get_data(as_text=True))

        # Regular user cannot access /admin or /admin/reset_password
        resp_admin = self.client.get("/admin")
        self.assertEqual(resp_admin.status_code, 302)
        self.assertTrue(resp_admin.headers["Location"].endswith("/admin_login"))

        resp_reset = self.client.get("/admin/reset_password")
        self.assertEqual(resp_reset.status_code, 302)
        self.assertTrue(resp_reset.headers["Location"].endswith("/admin_login"))

        # Persistence across a brand new Flask app instance using the same SQLite file
        app2 = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
            }
        )
        client2 = app2.test_client()
        token = extract_csrf_token(client2.get("/login").get_data(as_text=True))
        resp_persist = client2.post(
            "/login",
            data={
                "username": "alice",
                "password": "password123",
                "csrf_token": token,
            },
        )
        self.assertEqual(resp_persist.status_code, 302)
        self.assertTrue(resp_persist.headers["Location"].endswith("/user"))

    def test_admin_login_and_password_reset_flow(self):
        # Create a regular user first
        self._post_with_csrf(
            "/create_user",
            "/create_user",
            {"username": "bob", "password": "oldpassword"},
        )

        # Admin cannot log in on regular user /login page
        resp_wrong_portal = self._post_with_csrf(
            "/login",
            "/login",
            {"username": "admin", "password": "admin123"},
        )
        self.assertIn("Invalid username or password", resp_wrong_portal.get_data(as_text=True))

        # Admin logs in via /admin_login
        resp_admin_login = self._post_with_csrf(
            "/admin_login",
            "/admin_login",
            {"username": "admin", "password": "admin123"},
        )
        self.assertEqual(resp_admin_login.status_code, 302)
        self.assertTrue(resp_admin_login.headers["Location"].endswith("/admin"))

        # Admin page has link to password reset panel
        resp_admin = self.client.get("/admin")
        self.assertEqual(resp_admin.status_code, 200)
        admin_html = resp_admin.get_data(as_text=True)
        self.assertIn("Welcome admin to the Admin Panel", admin_html)
        self.assertIn("/admin/reset_password", admin_html)
        self.assertIn("bob", admin_html)

        # Admin resets bob's password
        resp_reset = self._post_with_csrf(
            "/admin/reset_password",
            "/admin/reset_password",
            {"username": "bob", "password": "newpassword456"},
        )
        self.assertEqual(resp_reset.status_code, 200)
        self.assertIn("has been reset", resp_reset.get_data(as_text=True))

        # Logout admin
        token = extract_csrf_token(self.client.get("/admin").get_data(as_text=True))
        self.client.post("/logout", data={"csrf_token": token})

        # Bob's old password no longer works
        resp_old = self._post_with_csrf(
            "/login",
            "/login",
            {"username": "bob", "password": "oldpassword"},
        )
        self.assertIn("Invalid username or password", resp_old.get_data(as_text=True))

        # Bob's new password works
        resp_new = self._post_with_csrf(
            "/login",
            "/login",
            {"username": "bob", "password": "newpassword456"},
        )
        self.assertEqual(resp_new.status_code, 302)
        self.assertTrue(resp_new.headers["Location"].endswith("/user"))


if __name__ == "__main__":
    unittest.main()
