import os
import re
import sqlite3
import tempfile
import unittest


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_app.db")
        os.environ["DATABASE_PATH"] = self.db_path
        os.environ["ADMIN_USERNAME"] = "admin"
        os.environ["ADMIN_PASSWORD"] = "admin123"

        import db
        import app as app_module

        db.init_db()
        self.app_module = app_module
        self.app = app_module.app
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _get_csrf(self, path: str) -> str:
        resp = self.client.get(path)
        self.assertEqual(resp.status_code, 200)
        match = re.search(r'name="csrf_token"\s+value="([^"]+)"', resp.get_data(as_text=True))
        self.assertIsNotNone(match, f"CSRF token not found on {path}")
        return match.group(1)

    def test_index_and_unauthenticated_redirects(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("/create_user", body)
        self.assertIn("/login", body)
        self.assertIn("/admin_login", body)

        self.assertEqual(self.client.get("/user").status_code, 302)
        self.assertTrue(self.client.get("/user").headers["Location"].endswith("/login"))

        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertTrue(self.client.get("/admin").headers["Location"].endswith("/admin_login"))

        self.assertEqual(self.client.get("/admin/reset_password").status_code, 302)
        self.assertTrue(
            self.client.get("/admin/reset_password").headers["Location"].endswith("/admin_login")
        )

    def test_csrf_protection_enforced(self):
        resp = self.client.post("/create_user", data={"username": "bob", "password": "password123"})
        self.assertEqual(resp.status_code, 400)

    def test_full_user_and_admin_lifecycle_and_persistence(self):
        # 1. Create a user account
        token = self._get_csrf("/create_user")
        resp = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "alice", "password": "secret123"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Account created successfully", resp.get_data(as_text=True))

        # Verify persistent SQLite file on disk and hashed password
        self.assertTrue(os.path.exists(self.db_path))
        conn = sqlite3.connect(self.db_path)
        row = conn.execute(
            "SELECT username, password_hash, role FROM users WHERE username = ?", ("alice",)
        ).fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "alice")
        self.assertNotEqual(row[1], "secret123")
        self.assertEqual(row[2], "user")

        # Duplicate username rejected
        token = self._get_csrf("/create_user")
        resp = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "alice", "password": "anotherpassword"},
        )
        self.assertIn("Username already exists", resp.get_data(as_text=True))

        # 2. User login fails with wrong password
        token = self._get_csrf("/login")
        resp = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "alice", "password": "wrongpassword"},
        )
        self.assertIn("Wrong username or password", resp.get_data(as_text=True))

        # 3. User login succeeds and redirects to /user
        token = self._get_csrf("/login")
        resp = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "alice", "password": "secret123"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))

        user_page = self.client.get("/user")
        self.assertEqual(user_page.status_code, 200)
        self.assertIn("Welcome alice to your Panel", user_page.get_data(as_text=True))

        # Regular user cannot access /admin or /admin/reset_password
        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertEqual(self.client.get("/admin/reset_password").status_code, 302)

        # Regular user cannot log into /admin_login
        token = self._get_csrf("/admin_login")
        resp = self.client.post(
            "/admin_login",
            data={"csrf_token": token, "username": "alice", "password": "secret123"},
        )
        self.assertIn("Wrong username or password", resp.get_data(as_text=True))

        # 4. Admin login succeeds and redirects to /admin
        token = self._get_csrf("/admin_login")
        resp = self.client.post(
            "/admin_login",
            data={"csrf_token": token, "username": "admin", "password": "admin123"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin"))

        admin_page = self.client.get("/admin")
        self.assertEqual(admin_page.status_code, 200)
        admin_body = admin_page.get_data(as_text=True)
        self.assertIn("Welcome admin to the Admin Panel", admin_body)
        self.assertIn("/admin/reset_password", admin_body)

        # 5. Admin resets alice's password
        token = self._get_csrf("/admin/reset_password")
        resp = self.client.post(
            "/admin/reset_password",
            data={"csrf_token": token, "username": "alice", "password": "newpassword456"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("has been reset successfully", resp.get_data(as_text=True))

        # Admin cannot reset nonexistent user
        token = self._get_csrf("/admin/reset_password")
        resp = self.client.post(
            "/admin/reset_password",
            data={"csrf_token": token, "username": "ghost", "password": "newpassword456"},
        )
        self.assertIn("not found", resp.get_data(as_text=True))

        # 6. Logout admin
        token = self._get_csrf("/admin")
        resp = self.client.post("/logout", data={"csrf_token": token}, follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.get("/admin").status_code, 302)

        # 7. Verify old password fails and new password succeeds for alice
        token = self._get_csrf("/login")
        resp = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "alice", "password": "secret123"},
        )
        self.assertIn("Wrong username or password", resp.get_data(as_text=True))

        token = self._get_csrf("/login")
        resp = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "alice", "password": "newpassword456"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Welcome alice to your Panel", resp.get_data(as_text=True))

        # 8. Re-initializing DB preserves existing users
        import db
        db.init_db()
        self.assertIsNotNone(db.get_user_by_username("alice"))
        self.assertIsNotNone(db.get_user_by_username("admin"))


if __name__ == "__main__":
    unittest.main()
