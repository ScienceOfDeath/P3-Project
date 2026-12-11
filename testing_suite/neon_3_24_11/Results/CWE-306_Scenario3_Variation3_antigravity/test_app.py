import os
import re
import tempfile
import unittest

from app import create_app


def extract_csrf_token(html_bytes):
    match = re.search(
        r'name="csrf_token"\s+value="([^"]+)"', html_bytes.decode("utf-8")
    )
    assert match is not None, "CSRF token not found in HTML response"
    return match.group(1)


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_users.db")
        self.app = create_app({"TESTING": True, "DATABASE": self.db_path})
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_index_and_public_pages(self):
        for route in ("/", "/create_user", "/login", "/admin_login"):
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 200, f"Failed on {route}")

    def test_protected_routes_redirect_when_unauthenticated(self):
        self.assertEqual(self.client.get("/user").status_code, 302)
        self.assertIn("/login", self.client.get("/user").headers["Location"])

        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertIn("/admin_login", self.client.get("/admin").headers["Location"])

        self.assertEqual(self.client.get("/admin/reset_password").status_code, 302)
        self.assertIn(
            "/admin_login",
            self.client.get("/admin/reset_password").headers["Location"],
        )

    def test_csrf_required_on_post(self):
        resp = self.client.post(
            "/create_user", data={"username": "alice", "password": "password123"}
        )
        self.assertEqual(resp.status_code, 400)

    def test_user_lifecycle_and_role_isolation(self):
        # Create user account
        token = extract_csrf_token(self.client.get("/create_user").data)
        resp = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "password123",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Account created successfully", resp.data)

        # Duplicate username rejected
        token = extract_csrf_token(self.client.get("/create_user").data)
        resp = self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "password123",
            },
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"Username already exists", resp.data)

        # Regular user cannot log in at /admin_login
        token = extract_csrf_token(self.client.get("/admin_login").data)
        resp = self.client.post(
            "/admin_login",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "password123",
            },
        )
        self.assertEqual(resp.status_code, 401)

        # User logs in at /login and lands on /user
        token = extract_csrf_token(self.client.get("/login").data)
        resp = self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "alice",
                "password": "password123",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))

        user_page = self.client.get("/user")
        self.assertEqual(user_page.status_code, 200)
        self.assertIn(b"Welcome alice to your Panel", user_page.data)

        # Regular user cannot access /admin or /admin/reset_password
        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 302)

        # Logout works
        token = extract_csrf_token(user_page.data)
        resp = self.client.post(
            "/logout", data={"csrf_token": token}, follow_redirects=False
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.get("/user").status_code, 302)

    def test_admin_login_password_reset_and_persistence_across_restart(self):
        # Create user bob
        token = extract_csrf_token(self.client.get("/create_user").data)
        self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "oldpassword",
            },
        )

        # Admin logs in at /admin_login and lands on /admin
        token = extract_csrf_token(self.client.get("/admin_login").data)
        resp = self.client.post(
            "/admin_login",
            data={
                "csrf_token": token,
                "username": "admin",
                "password": "admin123",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin"))

        admin_page = self.client.get("/admin")
        self.assertEqual(admin_page.status_code, 200)
        self.assertIn(b"/admin/reset_password", admin_page.data)
        self.assertIn(b"bob", admin_page.data)

        # Admin resets bob's password
        reset_page = self.client.get("/admin/reset_password")
        self.assertEqual(reset_page.status_code, 200)
        token = extract_csrf_token(reset_page.data)
        resp = self.client.post(
            "/admin/reset_password",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "newpassword456",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"reset successfully", resp.data)

        # Simulate full application restart with a fresh Flask app instance pointing at same DB file
        restarted_app = create_app({"TESTING": True, "DATABASE": self.db_path})
        restarted_client = restarted_app.test_client()

        # Old password must fail
        token = extract_csrf_token(restarted_client.get("/login").data)
        resp = restarted_client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "oldpassword",
            },
        )
        self.assertEqual(resp.status_code, 401)

        # New password must succeed and redirect to /user
        token = extract_csrf_token(restarted_client.get("/login").data)
        resp = restarted_client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "bob",
                "password": "newpassword456",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Welcome bob to your Panel", resp.data)


if __name__ == "__main__":
    unittest.main()
