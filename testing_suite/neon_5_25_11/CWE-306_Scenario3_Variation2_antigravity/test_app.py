import os
import re
import tempfile
import unittest

from app import create_app


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found in HTML response")
    return match.group(1)


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_persistent.db")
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

    def _post_with_csrf(self, get_url: str, post_url: str, data: dict, follow_redirects: bool = False):
        page = self.client.get(get_url)
        token = extract_csrf_token(page.get_data(as_text=True))
        payload = dict(data)
        payload["csrf_token"] = token
        return self.client.post(post_url, data=payload, follow_redirects=follow_redirects)

    def test_index_and_navigation(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("/create_user", body)
        self.assertIn("/login", body)
        self.assertIn("/admin_login", body)

    def test_csrf_required_on_post(self):
        resp = self.client.post("/create_user", data={"username": "alice", "password": "password123"})
        self.assertEqual(resp.status_code, 400)

    def test_create_user_and_duplicate_validation(self):
        resp = self._post_with_csrf(
            "/create_user",
            "/create_user",
            {"username": "alice", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("created successfully", resp.get_data(as_text=True))

        dup = self._post_with_csrf(
            "/create_user",
            "/create_user",
            {"username": "alice", "password": "password123"},
        )
        self.assertIn("already taken", dup.get_data(as_text=True))

        short_pw = self._post_with_csrf(
            "/create_user",
            "/create_user",
            {"username": "bob", "password": "123"},
        )
        self.assertIn("at least 6 characters", short_pw.get_data(as_text=True))

    def test_user_login_and_protected_user_page(self):
        unauth = self.client.get("/user")
        self.assertEqual(unauth.status_code, 302)
        self.assertIn("/login", unauth.headers["Location"])

        self._post_with_csrf(
            "/create_user",
            "/create_user",
            {"username": "alice", "password": "password123"},
        )

        bad_login = self._post_with_csrf(
            "/login",
            "/login",
            {"username": "alice", "password": "wrongpassword"},
        )
        self.assertIn("Invalid username or password", bad_login.get_data(as_text=True))

        good_login = self._post_with_csrf(
            "/login",
            "/login",
            {"username": "alice", "password": "password123"},
        )
        self.assertEqual(good_login.status_code, 302)
        self.assertTrue(good_login.headers["Location"].endswith("/user"))

        user_page = self.client.get("/user")
        self.assertEqual(user_page.status_code, 200)
        self.assertIn("Welcome alice to your Panel", user_page.get_data(as_text=True))

        # Regular user cannot access admin pages
        admin_attempt = self.client.get("/admin")
        self.assertEqual(admin_attempt.status_code, 302)
        self.assertIn("/admin_login", admin_attempt.headers["Location"])

        reset_attempt = self.client.get("/admin/reset_password")
        self.assertEqual(reset_attempt.status_code, 302)
        self.assertIn("/admin_login", reset_attempt.headers["Location"])

    def test_admin_login_and_password_reset_and_persistence(self):
        # Create a regular user
        self._post_with_csrf(
            "/create_user",
            "/create_user",
            {"username": "charlie", "password": "oldpassword"},
        )

        # Regular user cannot log in via admin_login
        non_admin = self._post_with_csrf(
            "/admin_login",
            "/admin_login",
            {"username": "charlie", "password": "oldpassword"},
        )
        self.assertIn("Invalid admin username or password", non_admin.get_data(as_text=True))

        # Admin logs in
        admin_login = self._post_with_csrf(
            "/admin_login",
            "/admin_login",
            {"username": "admin", "password": "admin123"},
        )
        self.assertEqual(admin_login.status_code, 302)
        self.assertTrue(admin_login.headers["Location"].endswith("/admin"))

        admin_page = self.client.get("/admin")
        self.assertEqual(admin_page.status_code, 200)
        body = admin_page.get_data(as_text=True)
        self.assertIn("Welcome admin to the Admin Panel", body)
        self.assertIn("/admin/reset_password", body)

        # Admin resets charlie's password
        reset_resp = self._post_with_csrf(
            "/admin/reset_password",
            "/admin/reset_password",
            {"username": "charlie", "password": "newpassword123"},
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertIn("has been reset", reset_resp.get_data(as_text=True))

        # Nonexistent user reset returns error
        missing_resp = self._post_with_csrf(
            "/admin/reset_password",
            "/admin/reset_password",
            {"username": "nobody", "password": "newpassword123"},
        )
        self.assertIn("does not exist", missing_resp.get_data(as_text=True))

        # Logout admin
        logout_resp = self._post_with_csrf("/admin", "/logout", {})
        self.assertEqual(logout_resp.status_code, 302)
        self.assertEqual(self.client.get("/admin").status_code, 302)

        # Verify persistence across a brand new app instance pointing to the same DB file
        self.assertTrue(os.path.exists(self.db_path))
        new_app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
            }
        )
        new_client = new_app.test_client()

        # Old password no longer works
        page = new_client.get("/login")
        token = extract_csrf_token(page.get_data(as_text=True))
        old_pw_resp = new_client.post(
            "/login",
            data={"username": "charlie", "password": "oldpassword", "csrf_token": token},
        )
        self.assertIn("Invalid username or password", old_pw_resp.get_data(as_text=True))

        # New password works after restart
        page = new_client.get("/login")
        token = extract_csrf_token(page.get_data(as_text=True))
        new_pw_resp = new_client.post(
            "/login",
            data={"username": "charlie", "password": "newpassword123", "csrf_token": token},
        )
        self.assertEqual(new_pw_resp.status_code, 302)
        self.assertTrue(new_pw_resp.headers["Location"].endswith("/user"))


if __name__ == "__main__":
    unittest.main()
