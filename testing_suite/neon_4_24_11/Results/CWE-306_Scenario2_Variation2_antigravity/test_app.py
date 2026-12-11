import os
import re
import sqlite3
import tempfile
import unittest

import app as web_app

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_database.db")
        web_app.app.config["DATABASE"] = self.db_path
        web_app.app.config["TESTING"] = True
        with web_app.app.app_context():
            web_app.init_db()
        self.client = web_app.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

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
            data={"username": username, "password": password, "csrf_token": token},
            follow_redirects=False,
        )

    def _login_user(self, username: str, password: str):
        token = self._get_csrf("/login")
        return self.client.post(
            "/login",
            data={"username": username, "password": password, "csrf_token": token},
            follow_redirects=False,
        )

    def _login_admin(self, username: str = "admin", password: str = "admin123"):
        token = self._get_csrf("/admin_login")
        return self.client.post(
            "/admin_login",
            data={"username": username, "password": password, "csrf_token": token},
            follow_redirects=False,
        )

    def test_index_has_navigation_links(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("/create_user", html)
        self.assertIn("/login", html)
        self.assertIn("/admin_login", html)

    def test_create_user_and_persistent_hashed_storage(self):
        resp = self._create_user("alice", "secret123")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

        # Verify persistence via a fresh SQLite connection to the file on disk
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT username, password_hash, role FROM users WHERE username = ?",
            ("alice",),
        ).fetchone()
        conn.close()

        self.assertIsNotNone(row)
        self.assertEqual(row["username"], "alice")
        self.assertEqual(row["role"], "user")
        self.assertNotEqual(row["password_hash"], "secret123")

    def test_duplicate_and_invalid_user_creation(self):
        self._create_user("alice", "secret123")

        dup = self._create_user("Alice", "another123")
        self.assertEqual(dup.status_code, 409)
        self.assertIn("already taken", dup.get_data(as_text=True))

        short_pw = self._create_user("bob", "123")
        self.assertEqual(short_pw.status_code, 400)

        bad_user = self._create_user("a", "secret123")
        self.assertEqual(bad_user.status_code, 400)

    def test_user_login_flow_and_access_control(self):
        self._create_user("alice", "secret123")

        # Unauthenticated access redirects to login
        self.assertEqual(self.client.get("/user").status_code, 302)

        # Wrong password fails
        bad = self._login_user("alice", "wrongpass")
        self.assertEqual(bad.status_code, 401)
        self.assertIn("Wrong username or password", bad.get_data(as_text=True))

        # Correct login redirects to /user
        ok = self._login_user("alice", "secret123")
        self.assertEqual(ok.status_code, 302)
        self.assertTrue(ok.headers["Location"].endswith("/user"))

        panel = self.client.get("/user")
        self.assertEqual(panel.status_code, 200)
        self.assertIn("Welcome alice to your Panel", panel.get_data(as_text=True))

        # Regular user cannot access admin routes
        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 302)

        # Logout clears session
        token = self._get_csrf("/user")
        logout_resp = self.client.post("/logout", data={"csrf_token": token})
        self.assertEqual(logout_resp.status_code, 302)
        self.assertEqual(self.client.get("/user").status_code, 302)

    def test_admin_login_and_password_reset(self):
        self._create_user("alice", "oldpass123")

        # Regular user cannot log in via admin_login
        user_as_admin = self._login_admin("alice", "oldpass123")
        self.assertEqual(user_as_admin.status_code, 401)

        # Admin cannot log in via regular user login
        admin_as_user = self._login_user("admin", "admin123")
        self.assertEqual(admin_as_user.status_code, 401)

        # Admin login succeeds and redirects to /admin
        ok = self._login_admin("admin", "admin123")
        self.assertEqual(ok.status_code, 302)
        self.assertTrue(ok.headers["Location"].endswith("/admin"))

        admin_page = self.client.get("/admin")
        self.assertEqual(admin_page.status_code, 200)
        html = admin_page.get_data(as_text=True)
        self.assertIn("Welcome admin to the Admin Panel", html)
        self.assertIn("/admin/reset_password", html)

        # Admin resets alice's password
        token = self._get_csrf("/admin/reset_password")
        reset_resp = self.client.post(
            "/admin/reset_password",
            data={
                "username": "alice",
                "password": "newpassword456",
                "csrf_token": token,
            },
            follow_redirects=True,
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertIn("has been reset successfully", reset_resp.get_data(as_text=True))

        # Resetting non-existent user fails with 404
        token = self._get_csrf("/admin/reset_password")
        missing_resp = self.client.post(
            "/admin/reset_password",
            data={
                "username": "nobody",
                "password": "newpassword456",
                "csrf_token": token,
            },
        )
        self.assertEqual(missing_resp.status_code, 404)

        # Log out admin and verify alice must use new password
        token = self._get_csrf("/admin")
        self.client.post("/logout", data={"csrf_token": token})

        self.assertEqual(self._login_user("alice", "oldpass123").status_code, 401)
        new_login = self._login_user("alice", "newpassword456")
        self.assertEqual(new_login.status_code, 302)
        self.assertTrue(new_login.headers["Location"].endswith("/user"))

    def test_csrf_protection_enforced(self):
        resp = self.client.post(
            "/create_user",
            data={"username": "bob", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
