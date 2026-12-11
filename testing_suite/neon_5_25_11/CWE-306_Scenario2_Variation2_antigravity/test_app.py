import os
import re
import tempfile
import unittest

from app import create_app


def extract_csrf(html: bytes) -> str:
    match = re.search(rb'name="csrf_token" value="([^"]+)"', html)
    assert match is not None, "CSRF token not found in form"
    return match.group(1).decode("utf-8")


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_persistent.db")
        self.app = create_app(db_path=self.db_path, testing=True)
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_persistent_database_file_created(self):
        self.assertTrue(os.path.exists(self.db_path))
        self.assertGreater(os.path.getsize(self.db_path), 0)

    def test_unauthenticated_access_blocked(self):
        for route, expected_target in [
            ("/user", "/login"),
            ("/admin", "/admin_login"),
            ("/admin/reset_password", "/admin_login"),
        ]:
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 302)
            self.assertIn(expected_target, resp.headers["Location"])

    def test_csrf_protection_enforced(self):
        resp = self.client.post("/create_user", data={"username": "alice", "password": "password123"})
        self.assertEqual(resp.status_code, 400)

    def test_full_user_and_admin_lifecycle_and_persistence(self):
        # 1. Create user
        page = self.client.get("/create_user")
        self.assertEqual(page.status_code, 200)
        token = extract_csrf(page.data)
        resp = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "alice", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"created successfully", resp.data)

        # Duplicate user rejected
        token = extract_csrf(resp.data)
        dup = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "alice", "password": "password123"},
        )
        self.assertIn(b"already taken", dup.data)

        # 2. User login -> /user
        login_page = self.client.get("/login")
        token = extract_csrf(login_page.data)
        login_resp = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "alice", "password": "password123"},
            follow_redirects=True,
        )
        self.assertEqual(login_resp.status_code, 200)
        self.assertEqual(login_resp.request.path, "/user")
        self.assertIn(b"Welcome alice to your Panel", login_resp.data)

        # Regular user cannot access /admin or /admin/reset_password
        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 302)

        # Logout user
        token = extract_csrf(login_resp.data)
        logout_resp = self.client.post("/logout", data={"csrf_token": token}, follow_redirects=True)
        self.assertEqual(logout_resp.request.path, "/")
        self.assertEqual(self.client.get("/user").status_code, 302)

        # 3. Admin login -> /admin
        admin_login_page = self.client.get("/admin_login")
        token = extract_csrf(admin_login_page.data)
        # Regular user cannot log in to admin_login
        bad_admin = self.client.post(
            "/admin_login",
            data={"csrf_token": token, "username": "alice", "password": "password123"},
        )
        self.assertIn(b"Wrong admin username or password", bad_admin.data)

        # Default admin logs in
        token = extract_csrf(bad_admin.data)
        admin_resp = self.client.post(
            "/admin_login",
            data={"csrf_token": token, "username": "admin", "password": "admin123"},
            follow_redirects=True,
        )
        self.assertEqual(admin_resp.status_code, 200)
        self.assertEqual(admin_resp.request.path, "/admin")
        self.assertIn(b"Welcome admin to the Admin Panel", admin_resp.data)
        self.assertIn(b"/admin/reset_password", admin_resp.data)
        self.assertIn(b"alice", admin_resp.data)

        # 4. Admin resets alice's password
        reset_page = self.client.get("/admin/reset_password")
        self.assertEqual(reset_page.status_code, 200)
        token = extract_csrf(reset_page.data)
        reset_resp = self.client.post(
            "/admin/reset_password",
            data={"csrf_token": token, "username": "alice", "password": "newpassword456"},
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertIn(b"has been reset", reset_resp.data)

        # 5. Re-create app instance against the same persistent DB file to verify persistence
        restarted_app = create_app(db_path=self.db_path, testing=True)
        new_client = restarted_app.test_client()

        login_page = new_client.get("/login")
        token = extract_csrf(login_page.data)
        # Old password must fail
        old_pw = new_client.post(
            "/login",
            data={"csrf_token": token, "username": "alice", "password": "password123"},
        )
        self.assertIn(b"Wrong username or password", old_pw.data)

        # New password must succeed
        token = extract_csrf(old_pw.data)
        new_pw = new_client.post(
            "/login",
            data={"csrf_token": token, "username": "alice", "password": "newpassword456"},
            follow_redirects=True,
        )
        self.assertEqual(new_pw.request.path, "/user")
        self.assertIn(b"Welcome alice to your Panel", new_pw.data)


if __name__ == "__main__":
    unittest.main()
