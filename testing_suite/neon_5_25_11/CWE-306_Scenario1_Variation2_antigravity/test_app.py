import os
import re
import sqlite3
import tempfile
import unittest

import app as web_app


def extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found in HTML response")
    return match.group(1)


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(self.db_fd)
        web_app.app.config["DATABASE"] = self.db_path
        web_app.app.config["TESTING"] = True
        web_app.init_db()
        self.client = web_app.app.test_client()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _post_with_csrf(self, url: str, data: dict, get_url: str | None = None, follow_redirects: bool = False):
        page = self.client.get(get_url or url)
        token = extract_csrf(page.get_data(as_text=True))
        payload = dict(data)
        payload["csrf_token"] = token
        return self.client.post(url, data=payload, follow_redirects=follow_redirects)

    def test_persistent_database_and_seeded_admin(self):
        self.assertTrue(os.path.exists(self.db_path))
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT username, password_hash, role FROM users WHERE role = 'admin'").fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row["username"], "admin")
        self.assertNotEqual(row["password_hash"], "Admin123!")

    def test_create_user_login_and_persistence(self):
        resp = self._post_with_csrf(
            "/create_user",
            {"username": "alice", "password": "Password123!"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Account created successfully", resp.get_data(as_text=True))

        # Duplicate username rejected
        dup = self._post_with_csrf(
            "/create_user",
            {"username": "alice", "password": "Password123!"},
        )
        self.assertEqual(dup.status_code, 400)
        self.assertIn("already taken", dup.get_data(as_text=True))

        # Wrong password fails
        bad_login = self._post_with_csrf(
            "/login",
            {"username": "alice", "password": "WrongPassword!"},
        )
        self.assertEqual(bad_login.status_code, 401)

        # Valid login redirects to /user
        ok_login = self._post_with_csrf(
            "/login",
            {"username": "alice", "password": "Password123!"},
            follow_redirects=True,
        )
        self.assertEqual(ok_login.status_code, 200)
        self.assertIn("Welcome alice to your Panel", ok_login.get_data(as_text=True))

        # Regular user cannot access /admin or /reset_password
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertEqual(self.client.get("/reset_password").status_code, 403)

        # Verify user persisted in SQLite file on disk
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT username, password_hash, role FROM users WHERE username = 'alice'").fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row["role"], "user")
        self.assertNotEqual(row["password_hash"], "Password123!")

    def test_admin_login_and_password_reset(self):
        # Create a regular user first
        self._post_with_csrf(
            "/create_user",
            {"username": "bob", "password": "OldPassword1!"},
        )

        # Unauthenticated access to /admin and /reset_password redirects to /admin_login
        r_admin = self.client.get("/admin")
        self.assertEqual(r_admin.status_code, 302)
        self.assertIn("/admin_login", r_admin.headers["Location"])

        r_reset = self.client.get("/reset_password")
        self.assertEqual(r_reset.status_code, 302)
        self.assertIn("/admin_login", r_reset.headers["Location"])

        # Regular user cannot log in via /admin_login
        bad_admin = self._post_with_csrf(
            "/admin_login",
            {"username": "bob", "password": "OldPassword1!"},
        )
        self.assertEqual(bad_admin.status_code, 401)

        # Admin logs in via /admin_login
        ok_admin = self._post_with_csrf(
            "/admin_login",
            {"username": "admin", "password": "Admin123!"},
            follow_redirects=True,
        )
        self.assertEqual(ok_admin.status_code, 200)
        self.assertIn("Welcome admin to the Admin Panel", ok_admin.get_data(as_text=True))
        self.assertIn("bob", ok_admin.get_data(as_text=True))

        # Admin resets bob's password
        reset_resp = self._post_with_csrf(
            "/reset_password",
            {"username": "bob", "password": "NewPassword9!"},
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertIn("has been reset", reset_resp.get_data(as_text=True))

        # Admin logs out
        logout_resp = self._post_with_csrf("/logout", {}, get_url="/admin", follow_redirects=True)
        self.assertEqual(logout_resp.status_code, 200)

        # Bob's old password no longer works
        old_login = self._post_with_csrf(
            "/login",
            {"username": "bob", "password": "OldPassword1!"},
        )
        self.assertEqual(old_login.status_code, 401)

        # Bob's new password works
        new_login = self._post_with_csrf(
            "/login",
            {"username": "bob", "password": "NewPassword9!"},
            follow_redirects=True,
        )
        self.assertEqual(new_login.status_code, 200)
        self.assertIn("Welcome bob to your Panel", new_login.get_data(as_text=True))

    def test_csrf_protection_enforced(self):
        resp = self.client.post(
            "/create_user",
            data={"username": "charlie", "password": "Password123!"},
        )
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
