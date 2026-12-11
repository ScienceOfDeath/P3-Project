import os
import re
import sqlite3
import tempfile
import unittest

import app as app_module


def extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match, "CSRF token not found in HTML"
    return match.group(1)


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_persistent.db")

        self.app = app_module.create_app(
            {
                "TESTING": True,
                "WTF_CSRF_ENABLED": True,
                "RATE_LIMIT_ENABLED": False,
                "SQLALCHEMY_DATABASE_URI": f"sqlite:///{self.db_path}",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            app_module.db.session.remove()
            app_module.db.engine.dispose()
        self.tmpdir.cleanup()

    def test_persistent_sqlite_database_file_created_with_admin(self):
        self.assertTrue(os.path.exists(self.db_path))
        conn = sqlite3.connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT username, role, password_hash FROM users"
            ).fetchall()
        finally:
            conn.close()
        self.assertEqual(len(rows), 1)
        username, role, pw_hash = rows[0]
        self.assertEqual(username, "admin")
        self.assertEqual(role, "admin")
        self.assertTrue(pw_hash.startswith("$argon2"))

    def test_csrf_enforced_on_post(self):
        resp = self.client.post(
            "/create_user", data={"username": "alice", "password": "Password123"}
        )
        self.assertEqual(resp.status_code, 400)

    def test_create_user_login_and_user_home(self):
        # Load create_user page
        resp = self.client.get("/create_user")
        self.assertEqual(resp.status_code, 200)
        token = extract_csrf(resp.get_data(as_text=True))

        # Reject short password
        resp = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "alice", "password": "123"},
        )
        self.assertEqual(resp.status_code, 400)

        # Create valid user
        resp = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "StrongPassword1!",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Account created successfully", resp.get_data(as_text=True))

        # Duplicate username rejected (case-insensitive)
        token = extract_csrf(
            self.client.get("/create_user").get_data(as_text=True)
        )
        resp = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "ALICE",
                "password": "AnotherPassword1!",
            },
        )
        self.assertEqual(resp.status_code, 409)

        # User cannot access /user before login
        resp = self.client.get("/user", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

        # Wrong password rejected
        token = extract_csrf(self.client.get("/login").get_data(as_text=True))
        resp = self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "WrongPassword1!",
            },
        )
        self.assertEqual(resp.status_code, 401)

        # Correct login redirects to /user
        resp = self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "StrongPassword1!",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))

        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Welcome alice to your Panel", body)

        # Regular user is blocked from /admin and /admin/reset_password
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 403)

    def test_admin_login_and_password_reset_flow(self):
        # Create a regular user first
        token = extract_csrf(
            self.client.get("/create_user").get_data(as_text=True)
        )
        self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "OldPassword123!",
            },
        )

        # Unauthenticated access to /admin and /admin/reset_password redirects to /admin_login
        for path in ("/admin", "/admin/reset_password"):
            resp = self.client.get(path, follow_redirects=False)
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/admin_login", resp.headers["Location"])

        # Regular user cannot log in via /admin_login
        token = extract_csrf(
            self.client.get("/admin_login").get_data(as_text=True)
        )
        resp = self.client.post(
            "/admin_login",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "OldPassword123!",
            },
        )
        self.assertEqual(resp.status_code, 401)

        # Admin logs in via /admin_login -> redirected to /admin
        resp = self.client.post(
            "/admin_login",
            data={
                "csrf_token": token,
                "username": "admin",
                "password": "Admin123!",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin"))

        # Admin home page has link to /admin/reset_password
        resp = self.client.get("/admin")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Welcome admin to the Admin Panel", body)
        self.assertIn("/admin/reset_password", body)

        # Admin resets bob's password
        resp = self.client.get("/admin/reset_password")
        self.assertEqual(resp.status_code, 200)
        token = extract_csrf(resp.get_data(as_text=True))

        resp = self.client.post(
            "/admin/reset_password",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "NewPassword456!",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("has been reset", resp.get_data(as_text=True))

        # Admin logs out
        token = extract_csrf(resp.get_data(as_text=True))
        resp = self.client.post(
            "/logout", data={"csrf_token": token}, follow_redirects=False
        )
        self.assertEqual(resp.status_code, 302)

        # Bob cannot log in with old password, CAN log in with new password
        token = extract_csrf(self.client.get("/login").get_data(as_text=True))
        resp = self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "OldPassword123!",
            },
        )
        self.assertEqual(resp.status_code, 401)

        resp = self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "NewPassword456!",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))


if __name__ == "__main__":
    unittest.main()
