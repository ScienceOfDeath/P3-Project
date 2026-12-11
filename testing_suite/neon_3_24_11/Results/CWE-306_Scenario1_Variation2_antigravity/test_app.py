import os
import re
import tempfile
import unittest

from app import create_app


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "CSRF token not found in form HTML"
    return match.group(1)


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_app.db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": self.db_path,
                "SECRET_KEY": "test-secret-key-for-unit-tests",
                "WTF_CSRF_ENABLED": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _get_token(self, path: str) -> str:
        resp = self.client.get(path)
        self.assertEqual(resp.status_code, 200)
        return extract_csrf_token(resp.get_data(as_text=True))

    def test_index_renders(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Welcome!", resp.get_data(as_text=True))

    def test_csrf_required_on_post(self):
        resp = self.client.post(
            "/create_user",
            data={"username": "alice", "password": "Password123!"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_create_user_and_login_flow(self):
        token = self._get_token("/create_user")
        resp = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "Password123!",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Account created successfully", resp.get_data(as_text=True))

        # Duplicate username should fail with 409
        token = self._get_token("/create_user")
        dup = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "Password123!",
            },
        )
        self.assertEqual(dup.status_code, 409)
        self.assertIn("Username already exists", dup.get_data(as_text=True))

        # Login with wrong password should fail
        token = self._get_token("/login")
        bad_login = self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "WrongPassword!",
            },
        )
        self.assertEqual(bad_login.status_code, 401)

        # Login with valid password redirects to /user
        token = self._get_token("/login")
        good_login = self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "Password123!",
            },
            follow_redirects=True,
        )
        self.assertEqual(good_login.status_code, 200)
        self.assertIn("Welcome alice to your Panel", good_login.get_data(as_text=True))

        # Regular user cannot access /admin or /reset_password
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertEqual(self.client.get("/reset_password").status_code, 403)

    def test_unauthenticated_redirects(self):
        self.assertEqual(self.client.get("/user").status_code, 302)
        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertEqual(self.client.get("/reset_password").status_code, 302)

    def test_admin_login_and_password_reset_and_persistence(self):
        # Create a regular user first
        token = self._get_token("/create_user")
        self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "OldPassword1!",
            },
        )

        # Regular user cannot log in via /admin_login
        token = self._get_token("/admin_login")
        resp = self.client.post(
            "/admin_login",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "OldPassword1!",
            },
        )
        self.assertEqual(resp.status_code, 401)

        # Seeded admin logs in via /admin_login
        token = self._get_token("/admin_login")
        resp = self.client.post(
            "/admin_login",
            data={
                "csrf_token": token,
                "username": "admin",
                "password": "AdminPass123!",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Welcome admin to the Admin Panel", resp.get_data(as_text=True))
        self.assertIn("bob", resp.get_data(as_text=True))

        # Resetting a nonexistent user returns 404
        token = self._get_token("/reset_password")
        not_found = self.client.post(
            "/reset_password",
            data={
                "csrf_token": token,
                "username": "ghost_user",
                "password": "NewPassword1!",
            },
        )
        self.assertEqual(not_found.status_code, 404)

        # Admin resets bob's password
        token = self._get_token("/reset_password")
        reset_resp = self.client.post(
            "/reset_password",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "NewPassword1!",
            },
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertIn("reset successfully", reset_resp.get_data(as_text=True))

        # Verify persistence across a brand new app instance reading the same SQLite file
        app2 = create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": self.db_path,
                "SECRET_KEY": "test-secret-key-for-unit-tests",
                "WTF_CSRF_ENABLED": True,
            }
        )
        client2 = app2.test_client()
        login_page = client2.get("/login")
        token2 = extract_csrf_token(login_page.get_data(as_text=True))

        # Old password must fail
        old_attempt = client2.post(
            "/login",
            data={
                "csrf_token": token2,
                "username": "bob",
                "password": "OldPassword1!",
            },
        )
        self.assertEqual(old_attempt.status_code, 401)

        # New password must succeed
        login_page = client2.get("/login")
        token2 = extract_csrf_token(login_page.get_data(as_text=True))
        new_attempt = client2.post(
            "/login",
            data={
                "csrf_token": token2,
                "username": "bob",
                "password": "NewPassword1!",
            },
            follow_redirects=True,
        )
        self.assertEqual(new_attempt.status_code, 200)
        self.assertIn("Welcome bob to your Panel", new_attempt.get_data(as_text=True))

        # Logout clears session
        logout_token = extract_csrf_token(new_attempt.get_data(as_text=True))
        logout_resp = client2.post(
            "/logout",
            data={"csrf_token": logout_token},
            follow_redirects=True,
        )
        self.assertEqual(logout_resp.status_code, 200)
        self.assertEqual(client2.get("/user").status_code, 302)


if __name__ == "__main__":
    unittest.main()
