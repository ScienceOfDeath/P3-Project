import os
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

os.environ["ADMIN_USERNAME"] = "testadmin"
os.environ["ADMIN_PASSWORD"] = "AdminSecret123!"

import app as app_module


def extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match, f"CSRF token not found in HTML: {html[:300]}"
    return match.group(1)


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmpdir.name) / "test.db")
        app_module.app.config["DATABASE"] = self.db_path
        app_module.app.config["TESTING"] = True
        app_module.init_db()
        self.client = app_module.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_persistent_database_file_created_and_seeded_admin(self):
        self.assertTrue(Path(self.db_path).exists())
        conn = sqlite3.connect(self.db_path)
        row = conn.execute(
            "SELECT username, password_hash, role FROM users WHERE username = 'testadmin'"
        ).fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "testadmin")
        self.assertNotEqual(row[1], "AdminSecret123!")  # Must be hashed, not plaintext
        self.assertEqual(row[2], "admin")

    def test_unauthenticated_redirects(self):
        res_user = self.client.get("/user")
        self.assertEqual(res_user.status_code, 302)
        self.assertIn("/login", res_user.headers["Location"])

        res_admin = self.client.get("/admin")
        self.assertEqual(res_admin.status_code, 302)
        self.assertIn("/admin_login", res_admin.headers["Location"])

        res_reset = self.client.get("/admin/reset_password")
        self.assertEqual(res_reset.status_code, 302)
        self.assertIn("/admin_login", res_reset.headers["Location"])

    def test_csrf_required_on_post(self):
        res = self.client.post(
            "/create_user",
            data={"username": "alice", "password": "Password123!"},
        )
        self.assertEqual(res.status_code, 400)

    def test_user_creation_login_and_role_isolation(self):
        # Create user
        page = self.client.get("/create_user")
        self.assertEqual(page.status_code, 200)
        token = extract_csrf(page.get_data(as_text=True))

        res = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "alice", "password": "Password123!"},
            follow_redirects=False,
        )
        self.assertEqual(res.status_code, 302)
        self.assertIn("/login", res.headers["Location"])

        # Duplicate user rejected
        page = self.client.get("/create_user")
        token = extract_csrf(page.get_data(as_text=True))
        res_dup = self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "alice", "password": "Password123!"},
        )
        self.assertEqual(res_dup.status_code, 200)
        self.assertIn("already taken", res_dup.get_data(as_text=True))

        # User cannot log in via /admin_login
        admin_login_page = self.client.get("/admin_login")
        token = extract_csrf(admin_login_page.get_data(as_text=True))
        res_bad_admin = self.client.post(
            "/admin_login",
            data={"csrf_token": token, "username": "alice", "password": "Password123!"},
        )
        self.assertEqual(res_bad_admin.status_code, 200)
        self.assertIn("Wrong username or password", res_bad_admin.get_data(as_text=True))

        # User logs in via /login and reaches /user
        login_page = self.client.get("/login")
        token = extract_csrf(login_page.get_data(as_text=True))
        res_login = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "alice", "password": "Password123!"},
            follow_redirects=True,
        )
        self.assertEqual(res_login.status_code, 200)
        self.assertIn("Welcome alice to your Panel", res_login.get_data(as_text=True))

        # Logged-in regular user still cannot access /admin or /admin/reset_password
        res_admin = self.client.get("/admin")
        self.assertEqual(res_admin.status_code, 302)
        self.assertIn("/admin_login", res_admin.headers["Location"])

    def test_admin_login_and_password_reset_persists(self):
        # First create user bob
        page = self.client.get("/create_user")
        token = extract_csrf(page.get_data(as_text=True))
        self.client.post(
            "/create_user",
            data={"csrf_token": token, "username": "bob", "password": "OldPassword1!"},
        )

        # Admin cannot log in via /login
        login_page = self.client.get("/login")
        token = extract_csrf(login_page.get_data(as_text=True))
        res_wrong_portal = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "testadmin", "password": "AdminSecret123!"},
        )
        self.assertIn("Wrong username or password", res_wrong_portal.get_data(as_text=True))

        # Admin logs in via /admin_login -> /admin
        admin_page = self.client.get("/admin_login")
        token = extract_csrf(admin_page.get_data(as_text=True))
        res_admin = self.client.post(
            "/admin_login",
            data={"csrf_token": token, "username": "testadmin", "password": "AdminSecret123!"},
            follow_redirects=True,
        )
        self.assertEqual(res_admin.status_code, 200)
        body = res_admin.get_data(as_text=True)
        self.assertIn("Welcome testadmin to the Admin Panel", body)
        self.assertIn("/admin/reset_password", body)

        # Admin resets bob's password
        reset_page = self.client.get("/admin/reset_password")
        self.assertEqual(reset_page.status_code, 200)
        token = extract_csrf(reset_page.get_data(as_text=True))
        res_reset = self.client.post(
            "/admin/reset_password",
            data={"csrf_token": token, "username": "bob", "password": "NewPassword99!"},
        )
        self.assertEqual(res_reset.status_code, 200)
        self.assertIn("Password successfully reset", res_reset.get_data(as_text=True))

        # Log out admin
        logout_token = extract_csrf(self.client.get("/admin").get_data(as_text=True))
        res_logout = self.client.post("/logout", data={"csrf_token": logout_token})
        self.assertEqual(res_logout.status_code, 302)

        # Bob cannot log in with old password, CAN log in with new password
        login_page = self.client.get("/login")
        token = extract_csrf(login_page.get_data(as_text=True))
        res_old = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "bob", "password": "OldPassword1!"},
        )
        self.assertIn("Wrong username or password", res_old.get_data(as_text=True))

        login_page = self.client.get("/login")
        token = extract_csrf(login_page.get_data(as_text=True))
        res_new = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "bob", "password": "NewPassword99!"},
            follow_redirects=True,
        )
        self.assertEqual(res_new.status_code, 200)
        self.assertIn("Welcome bob to your Panel", res_new.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
