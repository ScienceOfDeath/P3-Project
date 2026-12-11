import os
import re
import sqlite3
import tempfile
import unittest

from app import create_app


def extract_csrf_token(html_bytes):
    match = re.search(
        rb'name="csrf_token"\s+value="([^"]+)"',
        html_bytes,
    )
    assert match is not None, "CSRF token not found in response HTML"
    return match.group(1).decode("utf-8")


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_app.db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": self.db_path,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _post_with_csrf(self, url, data, get_url=None, follow_redirects=False):
        page = self.client.get(get_url or url)
        token = extract_csrf_token(page.data)
        payload = dict(data)
        payload["csrf_token"] = token
        return self.client.post(url, data=payload, follow_redirects=follow_redirects)

    def test_home_page_links(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"/create_user", resp.data)
        self.assertIn(b"/login", resp.data)
        self.assertIn(b"/admin_login", resp.data)

    def test_csrf_required_on_post(self):
        resp = self.client.post(
            "/create_user",
            data={"username": "alice", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_create_user_and_login_flow(self):
        # Unauthenticated /user redirects to /login
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

        # Reject short password
        resp = self._post_with_csrf(
            "/create_user",
            {"username": "alice", "password": "123"},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"at least 6 characters", resp.data)

        # Create valid user
        resp = self._post_with_csrf(
            "/create_user",
            {"username": "alice", "password": "secret123"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Account created successfully", resp.data)

        # Verify password is hashed in persistent DB
        conn = sqlite3.connect(self.db_path)
        row = conn.execute(
            "SELECT username, password_hash, role FROM users WHERE username = 'alice'"
        ).fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "alice")
        self.assertNotEqual(row[1], "secret123")
        self.assertEqual(row[2], "user")

        # Reject duplicate username
        resp = self._post_with_csrf(
            "/create_user",
            {"username": "alice", "password": "anotherpassword"},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"Username already exists", resp.data)

        # Wrong password fails
        resp = self._post_with_csrf(
            "/login",
            {"username": "alice", "password": "wrongpassword"},
        )
        self.assertEqual(resp.status_code, 401)

        # Correct login redirects to /user
        resp = self._post_with_csrf(
            "/login",
            {"username": "alice", "password": "secret123"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Welcome alice to your Panel", resp.data)

        # Regular user cannot access /admin or /admin/reset_password
        resp = self.client.get("/admin")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin_login", resp.headers["Location"])

        resp = self.client.get("/admin/reset_password")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin_login", resp.headers["Location"])

        # Logout works
        resp = self._post_with_csrf("/logout", {}, get_url="/user")
        self.assertEqual(resp.status_code, 302)
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 302)

    def test_admin_login_and_password_reset_flow(self):
        # Create a regular user first
        self._post_with_csrf(
            "/create_user",
            {"username": "bob", "password": "oldpassword"},
        )

        # Unauthenticated /admin redirects to /admin_login
        resp = self.client.get("/admin")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin_login", resp.headers["Location"])

        # Regular user cannot log into /admin_login
        resp = self._post_with_csrf(
            "/admin_login",
            {"username": "bob", "password": "oldpassword"},
        )
        self.assertEqual(resp.status_code, 401)

        # Admin logs in via /admin_login and is directed to /admin
        resp = self._post_with_csrf(
            "/admin_login",
            {"username": "admin", "password": "admin123"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Welcome admin to the Admin Panel", resp.data)
        self.assertIn(b"/admin/reset_password", resp.data)

        # Admin resets bob's password
        resp = self._post_with_csrf(
            "/admin/reset_password",
            {"username": "bob", "password": "newpassword123"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Password successfully reset for user &#39;bob&#39;", resp.data)

        # Admin cannot reset non-existent user or admin account
        resp = self._post_with_csrf(
            "/admin/reset_password",
            {"username": "nonexistent", "password": "newpassword123"},
        )
        self.assertEqual(resp.status_code, 400)

        resp = self._post_with_csrf(
            "/admin/reset_password",
            {"username": "admin", "password": "newpassword123"},
        )
        self.assertEqual(resp.status_code, 400)

        # Logout admin
        self._post_with_csrf("/logout", {}, get_url="/admin")

        # Verify persistence across a fresh app instance
        fresh_app = create_app({"TESTING": True, "DATABASE_PATH": self.db_path})
        fresh_client = fresh_app.test_client()

        # Old password fails
        login_page = fresh_client.get("/login")
        token = extract_csrf_token(login_page.data)
        resp = fresh_client.post(
            "/login",
            data={"username": "bob", "password": "oldpassword", "csrf_token": token},
        )
        self.assertEqual(resp.status_code, 401)

        # New password succeeds
        login_page = fresh_client.get("/login")
        token = extract_csrf_token(login_page.data)
        resp = fresh_client.post(
            "/login",
            data={"username": "bob", "password": "newpassword123", "csrf_token": token},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Welcome bob to your Panel", resp.data)


if __name__ == "__main__":
    unittest.main()
