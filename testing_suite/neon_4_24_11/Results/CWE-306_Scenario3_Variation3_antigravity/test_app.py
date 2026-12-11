import os
import re
import tempfile
import unittest

import db
from app import create_app


def extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "CSRF token not found in HTML response"
    return match.group(1)


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_persistent.db")
        os.environ["ADMIN_USERNAME"] = "admin"
        os.environ["ADMIN_PASSWORD"] = "SuperSecretAdmin123!"
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": self.db_path,
                "SECRET_KEY": "test-secret-key",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_persistent_database_file_created(self):
        self.assertTrue(os.path.exists(self.db_path))
        admin_user = db.get_user_by_username("admin", db_path=self.db_path)
        self.assertIsNotNone(admin_user)
        self.assertEqual(admin_user["role"], "admin")
        self.assertNotEqual(admin_user["password_hash"], "SuperSecretAdmin123!")

    def test_create_user_and_login_flow(self):
        # Load create_user page and extract CSRF token
        resp = self.client.get("/create_user")
        self.assertEqual(resp.status_code, 200)
        token = extract_csrf(resp.get_data(as_text=True))

        # Create user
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
        self.assertIn("created successfully", resp.get_data(as_text=True))

        # Duplicate user rejected (case-insensitive)
        resp = self.client.get("/create_user")
        token = extract_csrf(resp.get_data(as_text=True))
        resp = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "Alice",
                "password": "Password123!",
            },
        )
        self.assertEqual(resp.status_code, 409)
        self.assertIn("Username already exists", resp.get_data(as_text=True))

        # Login as alice -> redirected to /user
        resp = self.client.get("/login")
        token = extract_csrf(resp.get_data(as_text=True))
        resp = self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "Password123!",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))

        # Access /user
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Welcome alice to your Panel", resp.get_data(as_text=True))

        # Regular user cannot access /admin or /admin/reset_password
        resp = self.client.get("/admin", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin_login"))

        resp = self.client.get("/admin/reset_password", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin_login"))

    def test_regular_user_cannot_admin_login(self):
        db.create_user_account("bob", "BobPassword123!", role="user", db_path=self.db_path)

        resp = self.client.get("/admin_login")
        token = extract_csrf(resp.get_data(as_text=True))
        resp = self.client.post(
            "/admin_login",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "BobPassword123!",
            },
        )
        self.assertEqual(resp.status_code, 401)
        self.assertIn("Wrong admin username or password", resp.get_data(as_text=True))

    def test_admin_login_and_password_reset_persists(self):
        db.create_user_account("charlie", "OldPassword123!", role="user", db_path=self.db_path)

        # Admin login
        resp = self.client.get("/admin_login")
        token = extract_csrf(resp.get_data(as_text=True))
        resp = self.client.post(
            "/admin_login",
            data={
                "csrf_token": token,
                "username": "admin",
                "password": "SuperSecretAdmin123!",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin"))

        # Admin home page has link to password reset panel
        resp = self.client.get("/admin")
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Welcome admin to the Admin Panel", html)
        self.assertIn("/admin/reset_password", html)

        # Reset charlie's password
        resp = self.client.get("/admin/reset_password")
        self.assertEqual(resp.status_code, 200)
        token = extract_csrf(resp.get_data(as_text=True))
        resp = self.client.post(
            "/admin/reset_password",
            data={
                "csrf_token": token,
                "username": "charlie",
                "password": "NewPassword456!",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("has been reset successfully", resp.get_data(as_text=True))

        # Verify persistence across a fresh app instance using the same DB file
        fresh_app = create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": self.db_path,
                "SECRET_KEY": "test-secret-key",
            }
        )
        fresh_client = fresh_app.test_client()

        # Old password fails
        resp = fresh_client.get("/login")
        token = extract_csrf(resp.get_data(as_text=True))
        resp = fresh_client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "charlie",
                "password": "OldPassword123!",
            },
        )
        self.assertEqual(resp.status_code, 401)

        # New password succeeds
        resp = fresh_client.get("/login")
        token = extract_csrf(resp.get_data(as_text=True))
        resp = fresh_client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "charlie",
                "password": "NewPassword456!",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))

    def test_csrf_protection_enforced(self):
        resp = self.client.post(
            "/create_user",
            data={"username": "no_csrf", "password": "Password123!"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_unauthenticated_redirects(self):
        self.assertEqual(self.client.get("/user").status_code, 302)
        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 302)

    def test_logout_clears_session(self):
        db.create_user_account("dave", "DavePassword123!", role="user", db_path=self.db_path)
        resp = self.client.get("/login")
        token = extract_csrf(resp.get_data(as_text=True))
        self.client.post(
            "/login",
            data={"csrf_token": token, "username": "dave", "password": "DavePassword123!"},
        )
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 200)
        token = extract_csrf(resp.get_data(as_text=True))

        resp = self.client.post("/logout", data={"csrf_token": token})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.get("/user").status_code, 302)


if __name__ == "__main__":
    unittest.main()
