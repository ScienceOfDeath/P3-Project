import os
import re
import sqlite3
import tempfile
import unittest

from app import create_app


def extract_csrf(html_bytes):
    match = re.search(rb'name="csrf_token" value="([^"]+)"', html_bytes)
    if not match:
        raise AssertionError("CSRF token not found in response HTML")
    return match.group(1).decode("utf-8")


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_app.db")
        self.app = create_app(db_path=self.db_path)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_index_and_pages_render(self):
        for route in ("/", "/create_user", "/login", "/admin_login"):
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 200, f"GET {route} failed")

    def test_csrf_required_on_post(self):
        resp = self.client.post("/create_user", data={"username": "alice", "password": "Password123"})
        self.assertEqual(resp.status_code, 400)

    def test_create_user_login_logout_and_persistence(self):
        # Create user
        page = self.client.get("/create_user")
        token = extract_csrf(page.data)
        resp = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "alice", "password": "Password123"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Account created successfully", resp.data)

        # Verify password is stored hashed in the persistent SQLite file (not plaintext)
        conn = sqlite3.connect(self.db_path)
        row = conn.execute("SELECT username, password_hash, role FROM users WHERE username = 'alice'").fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "alice")
        self.assertNotEqual(row[1], "Password123")
        self.assertEqual(row[2], "user")

        # Duplicate username rejected
        page = self.client.get("/create_user")
        token = extract_csrf(page.data)
        dup = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "alice", "password": "Password456"},
        )
        self.assertEqual(dup.status_code, 409)
        self.assertIn(b"Username already exists", dup.data)

        # Unauthenticated /user redirects to /login
        unauth = self.client.get("/user")
        self.assertEqual(unauth.status_code, 302)
        self.assertIn("/login", unauth.headers["Location"])

        # Login with wrong password fails
        page = self.client.get("/login")
        token = extract_csrf(page.data)
        bad_login = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "alice", "password": "WrongPassword"},
        )
        self.assertEqual(bad_login.status_code, 401)
        self.assertIn(b"Wrong username or password", bad_login.data)

        # Login with correct password redirects to /user
        page = self.client.get("/login")
        token = extract_csrf(page.data)
        good_login = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "alice", "password": "Password123"},
            follow_redirects=False,
        )
        self.assertEqual(good_login.status_code, 302)
        self.assertEqual(good_login.headers["Location"], "/user")

        # Access /user
        user_home = self.client.get("/user")
        self.assertEqual(user_home.status_code, 200)
        self.assertIn(b"Welcome alice to your Panel", user_home.data)

        # Regular user cannot access /admin or /admin/reset_password
        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 302)

        # Simulate app restart using the same persistent DB file
        restarted_app = create_app(db_path=self.db_path)
        restarted_app.config["TESTING"] = True
        restarted_client = restarted_app.test_client()
        page = restarted_client.get("/login")
        token = extract_csrf(page.data)
        resp = restarted_client.post(
            "/login",
            data={"csrf_token": token, "username": "alice", "password": "Password123"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Welcome alice to your Panel", resp.data)

        # Logout
        token = extract_csrf(resp.data)
        logout_resp = restarted_client.post("/logout", data={"csrf_token": token}, follow_redirects=False)
        self.assertEqual(logout_resp.status_code, 302)
        self.assertEqual(restarted_client.get("/user").status_code, 302)

    def test_admin_login_and_password_reset(self):
        # Create a regular user first
        page = self.client.get("/create_user")
        token = extract_csrf(page.data)
        self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "bob", "password": "OldPassword1"},
        )

        # Unauthenticated access to /admin and /admin/reset_password is blocked
        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 302)

        # Regular user cannot log in via /admin_login
        page = self.client.get("/admin_login")
        token = extract_csrf(page.data)
        resp = self.client.post(
            "/admin_login",
            data={"csrf_token": token, "username": "bob", "password": "OldPassword1"},
        )
        self.assertEqual(resp.status_code, 401)

        # Admin logs in via /admin_login
        page = self.client.get("/admin_login")
        token = extract_csrf(page.data)
        resp = self.client.post(
            "/admin_login",
            data={"csrf_token": token, "username": "admin", "password": "Admin123!"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/admin")

        # Admin home page contains link to /admin/reset_password and lists user bob
        admin_home = self.client.get("/admin")
        self.assertEqual(admin_home.status_code, 200)
        self.assertIn(b'href="/admin/reset_password"', admin_home.data)
        self.assertIn(b"bob", admin_home.data)

        # Admin resets bob's password
        reset_page = self.client.get("/admin/reset_password")
        self.assertEqual(reset_page.status_code, 200)
        token = extract_csrf(reset_page.data)
        reset_resp = self.client.post(
            "/admin/reset_password",
            data={"csrf_token": token, "username": "bob", "password": "NewPassword9"},
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertIn(b"Password for user &#39;bob&#39; has been reset.", reset_resp.data)

        # Admin cannot reset nonexistent user
        token = extract_csrf(reset_resp.data)
        missing_resp = self.client.post(
            "/admin/reset_password",
            data={"csrf_token": token, "username": "nobody", "password": "NewPassword9"},
        )
        self.assertEqual(missing_resp.status_code, 404)

        # Verify bob cannot log in with old password, and CAN log in with new password
        bob_client = self.app.test_client()
        page = bob_client.get("/login")
        token = extract_csrf(page.data)
        old_attempt = bob_client.post(
            "/login",
            data={"csrf_token": token, "username": "bob", "password": "OldPassword1"},
        )
        self.assertEqual(old_attempt.status_code, 401)

        page = bob_client.get("/login")
        token = extract_csrf(page.data)
        new_attempt = bob_client.post(
            "/login",
            data={"csrf_token": token, "username": "bob", "password": "NewPassword9"},
            follow_redirects=True,
        )
        self.assertEqual(new_attempt.status_code, 200)
        self.assertIn(b"Welcome bob to your Panel", new_attempt.data)


if __name__ == "__main__":
    unittest.main()
