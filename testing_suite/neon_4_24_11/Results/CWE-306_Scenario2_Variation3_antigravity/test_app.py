import os
import re
import tempfile
import unittest

from app import create_app


def extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "CSRF token not found in response HTML"
    return match.group(1)


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test.db")
        self.app = create_app(db_path=self.db_path)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_index_has_navigation_links(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("/create_user", body)
        self.assertIn("/login", body)
        self.assertIn("/admin_login", body)

    def test_create_user_and_login_flow(self):
        # GET create_user page
        resp = self.client.get("/create_user")
        self.assertEqual(resp.status_code, 200)
        token = extract_csrf(resp.get_data(as_text=True))

        # Create user
        resp = self.client.post(
            "/create_user",
            data={"username": "alice", "password": "secret123", "csrf_token": token},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("created successfully", resp.get_data(as_text=True))

        # Duplicate user rejected
        resp = self.client.post(
            "/create_user",
            data={"username": "alice", "password": "secret123", "csrf_token": token},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("already taken", resp.get_data(as_text=True))

        # Wrong password rejected
        resp = self.client.get("/login")
        token = extract_csrf(resp.get_data(as_text=True))
        resp = self.client.post(
            "/login",
            data={"username": "alice", "password": "wrong", "csrf_token": token},
        )
        self.assertEqual(resp.status_code, 401)
        self.assertIn("Wrong username or password", resp.get_data(as_text=True))

        # Valid login redirects to /user
        resp = self.client.post(
            "/login",
            data={"username": "alice", "password": "secret123", "csrf_token": token},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))

        # Access /user
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Welcome alice to your Panel", resp.get_data(as_text=True))

    def test_regular_user_cannot_access_admin_or_reset(self):
        # Create and log in as bob
        token = extract_csrf(self.client.get("/create_user").get_data(as_text=True))
        self.client.post(
            "/create_user",
            data={"username": "bob", "password": "password1", "csrf_token": token},
        )
        token = extract_csrf(self.client.get("/login").get_data(as_text=True))
        self.client.post(
            "/login",
            data={"username": "bob", "password": "password1", "csrf_token": token},
        )

        # Regular user cannot access /admin or /admin/reset_password
        resp = self.client.get("/admin", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin_login"))

        resp = self.client.get("/admin/reset_password", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin_login"))

        # Regular user cannot log in via /admin_login
        token = extract_csrf(self.client.get("/admin_login").get_data(as_text=True))
        resp = self.client.post(
            "/admin_login",
            data={"username": "bob", "password": "password1", "csrf_token": token},
        )
        self.assertEqual(resp.status_code, 401)

    def test_admin_login_and_password_reset_and_persistence(self):
        # Create user charlie
        token = extract_csrf(self.client.get("/create_user").get_data(as_text=True))
        self.client.post(
            "/create_user",
            data={"username": "charlie", "password": "oldpassword", "csrf_token": token},
        )

        # Admin logs in via /admin_login
        token = extract_csrf(self.client.get("/admin_login").get_data(as_text=True))
        resp = self.client.post(
            "/admin_login",
            data={"username": "admin", "password": "admin123", "csrf_token": token},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin"))

        # Admin panel contains link to /admin/reset_password
        resp = self.client.get("/admin")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Welcome admin to the Admin Panel", body)
        self.assertIn("/admin/reset_password", body)
        self.assertIn("charlie", body)

        # Admin resets charlie's password
        resp = self.client.get("/admin/reset_password")
        self.assertEqual(resp.status_code, 200)
        token = extract_csrf(resp.get_data(as_text=True))
        resp = self.client.post(
            "/admin/reset_password",
            data={"username": "charlie", "password": "newpassword", "csrf_token": token},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("reset successfully", resp.get_data(as_text=True))

        # Resetting non-existent user returns 400
        resp = self.client.post(
            "/admin/reset_password",
            data={"username": "nobody", "password": "newpassword", "csrf_token": token},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("not found", resp.get_data(as_text=True))

        # Verify persistence across a brand new app instance reading the same SQLite file
        restarted_app = create_app(db_path=self.db_path)
        restarted_app.config["TESTING"] = True
        new_client = restarted_app.test_client()

        token = extract_csrf(new_client.get("/login").get_data(as_text=True))
        # Old password fails
        resp = new_client.post(
            "/login",
            data={"username": "charlie", "password": "oldpassword", "csrf_token": token},
        )
        self.assertEqual(resp.status_code, 401)
        # New password succeeds
        resp = new_client.post(
            "/login",
            data={"username": "charlie", "password": "newpassword", "csrf_token": token},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/user"))

    def test_logout_clears_session(self):
        token = extract_csrf(self.client.get("/admin_login").get_data(as_text=True))
        self.client.post(
            "/admin_login",
            data={"username": "admin", "password": "admin123", "csrf_token": token},
        )
        self.assertEqual(self.client.get("/admin").status_code, 200)

        token = extract_csrf(self.client.get("/admin").get_data(as_text=True))
        resp = self.client.post("/logout", data={"csrf_token": token}, follow_redirects=False)
        self.assertEqual(resp.status_code, 302)

        resp = self.client.get("/admin", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/admin_login"))

    def test_csrf_protection_enforced(self):
        resp = self.client.post(
            "/create_user",
            data={"username": "eve", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
