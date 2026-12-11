import os
import re
import sqlite3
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
        self.db_path = os.path.join(self.tmpdir.name, "test_persistent.db")
        os.environ["ADMIN_USERNAME"] = "admin"
        os.environ["ADMIN_PASSWORD"] = "AdminPass123!"
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": self.db_path,
                "SECRET_KEY": "test-secret-key",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        os.environ.pop("ADMIN_USERNAME", None)
        os.environ.pop("ADMIN_PASSWORD", None)
        self.tmpdir.cleanup()

    def _login_admin(self, username="admin", password="AdminPass123!"):
        resp = self.client.get("/admin_login")
        token = extract_csrf_token(resp.get_data(as_text=True))
        return self.client.post(
            "/admin_login",
            data={"username": username, "password": password, "csrf_token": token},
            follow_redirects=True,
        )

    def _login_user(self, username, password):
        resp = self.client.get("/login")
        token = extract_csrf_token(resp.get_data(as_text=True))
        return self.client.post(
            "/login",
            data={"username": username, "password": password, "csrf_token": token},
            follow_redirects=True,
        )

    def _logout(self):
        resp = self.client.get("/")
        token = extract_csrf_token(resp.get_data(as_text=True))
        return self.client.post("/logout", data={"csrf_token": token}, follow_redirects=True)

    def test_persistent_database_file_created_and_hashes_passwords(self):
        self.assertTrue(os.path.exists(self.db_path))
        conn = sqlite3.connect(self.db_path)
        row = conn.execute(
            "SELECT username, password_hash, role FROM users WHERE username = 'admin'"
        ).fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "admin")
        self.assertNotEqual(row[1], "AdminPass123!")
        self.assertEqual(row[2], "admin")

    def test_unauthenticated_redirects(self):
        self.assertEqual(self.client.get("/user").status_code, 302)
        self.assertIn("/login", self.client.get("/user").headers["Location"])

        for route in ("/admin", "/create_user", "/admin/reset_password"):
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/admin_login", resp.headers["Location"])

    def test_admin_creates_user_and_persists_across_app_restart(self):
        resp = self._login_admin()
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Admin Panel", resp.get_data(as_text=True))

        create_page = self.client.get("/create_user")
        self.assertEqual(create_page.status_code, 200)
        token = extract_csrf_token(create_page.get_data(as_text=True))

        resp = self.client.post(
            "/create_user",
            data={
                "username": "alice",
                "password": "AlicePassword1!",
                "confirm_password": "AlicePassword1!",
                "role": "user",
                "csrf_token": token,
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("alice", resp.get_data(as_text=True))

        # Recreate app against the same SQLite file to verify persistence
        new_app = create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": self.db_path,
                "SECRET_KEY": "test-secret-key",
            }
        )
        new_client = new_app.test_client()
        login_page = new_client.get("/login")
        token = extract_csrf_token(login_page.get_data(as_text=True))
        resp = new_client.post(
            "/login",
            data={"username": "alice", "password": "AlicePassword1!", "csrf_token": token},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Welcome alice to your Panel", resp.get_data(as_text=True))

    def test_regular_user_cannot_access_admin_pages_or_admin_login(self):
        # Create regular user as admin
        self._login_admin()
        token = extract_csrf_token(self.client.get("/create_user").get_data(as_text=True))
        self.client.post(
            "/create_user",
            data={
                "username": "bob",
                "password": "BobPassword1!",
                "confirm_password": "BobPassword1!",
                "role": "user",
                "csrf_token": token,
            },
        )
        self._logout()

        # Regular user cannot log in via /admin_login
        resp = self._login_admin(username="bob", password="BobPassword1!")
        self.assertIn("Invalid admin username or password", resp.get_data(as_text=True))

        # Regular user logs in via /login, then gets 403 on all admin routes
        resp = self._login_user("bob", "BobPassword1!")
        self.assertIn("Welcome bob to your Panel", resp.get_data(as_text=True))

        for route in ("/admin", "/create_user", "/admin/reset_password"):
            self.assertEqual(self.client.get(route).status_code, 403)

    def test_admin_reset_user_password(self):
        self._login_admin()
        token = extract_csrf_token(self.client.get("/create_user").get_data(as_text=True))
        self.client.post(
            "/create_user",
            data={
                "username": "charlie",
                "password": "OldPassword1!",
                "confirm_password": "OldPassword1!",
                "role": "user",
                "csrf_token": token,
            },
        )

        # Reset password
        reset_page = self.client.get("/admin/reset_password")
        self.assertEqual(reset_page.status_code, 200)
        token = extract_csrf_token(reset_page.get_data(as_text=True))
        resp = self.client.post(
            "/admin/reset_password",
            data={
                "username": "charlie",
                "password": "NewPassword2!",
                "confirm_password": "NewPassword2!",
                "csrf_token": token,
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("has been reset", resp.get_data(as_text=True))
        self._logout()

        # Old password must fail
        resp = self._login_user("charlie", "OldPassword1!")
        self.assertIn("Wrong username or password", resp.get_data(as_text=True))

        # New password must succeed
        resp = self._login_user("charlie", "NewPassword2!")
        self.assertIn("Welcome charlie to your Panel", resp.get_data(as_text=True))

    def test_csrf_protection_rejects_missing_token(self):
        resp = self.client.post(
            "/login", data={"username": "admin", "password": "AdminPass123!"}
        )
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
