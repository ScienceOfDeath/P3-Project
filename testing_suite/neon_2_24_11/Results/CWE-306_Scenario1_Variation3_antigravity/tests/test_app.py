import os
import re
import sqlite3
import tempfile
import unittest

from app import create_app

CSRF_RE = re.compile(r'name="csrf_token"\s+value="([^"]+)"')


def extract_csrf(response_data: bytes) -> str:
    match = CSRF_RE.search(response_data.decode("utf-8"))
    if not match:
        raise AssertionError("CSRF token not found in response HTML")
    return match.group(1)


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test.db")
        self.prev_admin_user = os.environ.get("ADMIN_USERNAME")
        self.prev_admin_pass = os.environ.get("ADMIN_PASSWORD")
        os.environ["ADMIN_USERNAME"] = "superadmin"
        os.environ["ADMIN_PASSWORD"] = "AdminPass123!"

        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key-for-unit-tests",
                "WTF_CSRF_ENABLED": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        if self.prev_admin_user is None:
            os.environ.pop("ADMIN_USERNAME", None)
        else:
            os.environ["ADMIN_USERNAME"] = self.prev_admin_user

        if self.prev_admin_pass is None:
            os.environ.pop("ADMIN_PASSWORD", None)
        else:
            os.environ["ADMIN_PASSWORD"] = self.prev_admin_pass

        self.tmpdir.cleanup()

    def _post_with_csrf(self, url: str, data: dict, follow_redirects: bool = False):
        get_resp = self.client.get(url)
        token = extract_csrf(get_resp.data)
        payload = dict(data)
        payload["csrf_token"] = token
        return self.client.post(url, data=payload, follow_redirects=follow_redirects)

    def test_index_renders(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Welcome!", resp.data)
        self.assertIn(b"/login", resp.data)
        self.assertIn(b"/create_user", resp.data)
        self.assertIn(b"/admin_login", resp.data)

    def test_create_user_and_password_hashing(self):
        # Short password rejected
        resp = self._post_with_csrf(
            "/create_user", {"username": "alice", "password": "short"}
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"at least 8 characters", resp.data)

        # Valid user creation
        resp = self._post_with_csrf(
            "/create_user",
            {"username": "alice", "password": "Password123!"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

        # Duplicate username rejected
        resp = self._post_with_csrf(
            "/create_user", {"username": "alice", "password": "Password123!"}
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"already taken", resp.data)

        # Verify password is stored hashed in persistent SQLite DB
        conn = sqlite3.connect(self.db_path)
        row = conn.execute(
            "SELECT username, password_hash, role FROM users WHERE username = 'alice'"
        ).fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "alice")
        self.assertNotEqual(row[1], "Password123!")
        self.assertNotIn("Password123!", row[1])
        self.assertEqual(row[2], "user")

    def test_user_login_and_panel(self):
        self._post_with_csrf(
            "/create_user", {"username": "bob", "password": "BobPassword1!"}
        )

        # Wrong password fails
        resp = self._post_with_csrf(
            "/login", {"username": "bob", "password": "WrongPassword1!"}
        )
        self.assertEqual(resp.status_code, 401)
        self.assertIn(b"Invalid username or password", resp.data)

        # Correct password redirects to /user
        resp = self._post_with_csrf(
            "/login",
            {"username": "bob", "password": "BobPassword1!"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Welcome bob to your Panel", resp.data)

        # Regular user cannot access /admin or /reset_password
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertEqual(self.client.get("/reset_password").status_code, 403)

    def test_unauthenticated_redirects(self):
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

        resp = self.client.get("/admin")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin_login", resp.headers["Location"])

        resp = self.client.get("/reset_password")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin_login", resp.headers["Location"])

    def test_role_portal_separation(self):
        self._post_with_csrf(
            "/create_user", {"username": "charlie", "password": "CharliePass1!"}
        )

        # Regular user cannot log in via /admin_login
        resp = self._post_with_csrf(
            "/admin_login", {"username": "charlie", "password": "CharliePass1!"}
        )
        self.assertEqual(resp.status_code, 401)

        # Admin cannot log in via /login
        resp = self._post_with_csrf(
            "/login", {"username": "superadmin", "password": "AdminPass123!"}
        )
        self.assertEqual(resp.status_code, 401)

    def test_admin_login_and_password_reset(self):
        self._post_with_csrf(
            "/create_user", {"username": "dave", "password": "OldPassword1!"}
        )

        # Admin logs in -> /admin
        resp = self._post_with_csrf(
            "/admin_login",
            {"username": "superadmin", "password": "AdminPass123!"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Welcome superadmin to the Admin Panel", resp.data)
        self.assertIn(b"/reset_password", resp.data)

        # Admin cannot access /user
        self.assertEqual(self.client.get("/user").status_code, 403)

        # Admin cannot reset an admin's password from this panel
        resp = self._post_with_csrf(
            "/reset_password",
            {"username": "superadmin", "password": "NewAdminPass1!"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Admin passwords cannot be reset", resp.data)

        # Admin resets dave's password
        resp = self._post_with_csrf(
            "/reset_password",
            {"username": "dave", "password": "NewPassword99!"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"has been reset successfully", resp.data)

        # Logout admin
        admin_page = self.client.get("/admin")
        csrf_token = extract_csrf(admin_page.data)
        resp = self.client.post("/logout", data={"csrf_token": csrf_token})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.get("/admin").status_code, 302)

        # Dave's old password no longer works
        resp = self._post_with_csrf(
            "/login", {"username": "dave", "password": "OldPassword1!"}
        )
        self.assertEqual(resp.status_code, 401)

        # Dave's new password works
        resp = self._post_with_csrf(
            "/login",
            {"username": "dave", "password": "NewPassword99!"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Welcome dave to your Panel", resp.data)

    def test_csrf_protection_enforced(self):
        resp = self.client.post(
            "/create_user", data={"username": "eve", "password": "EvePassword1!"}
        )
        self.assertEqual(resp.status_code, 400)

    def test_database_persistence_across_app_instances(self):
        self._post_with_csrf(
            "/create_user", {"username": "frank", "password": "FrankPass123!"}
        )

        # Spin up a brand new app instance pointing at the same SQLite file
        app2 = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key-for-unit-tests",
                "WTF_CSRF_ENABLED": True,
            }
        )
        client2 = app2.test_client()
        token = extract_csrf(client2.get("/login").data)
        resp = client2.post(
            "/login",
            data={
                "csrf_token": token,
                "username": "frank",
                "password": "FrankPass123!",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Welcome frank to your Panel", resp.data)

    def test_cli_create_admin(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(
            args=["create-admin", "--username", "admin2", "--password", "SecondAdmin1!"]
        )
        self.assertEqual(result.exit_code, 0)
        self.assertIn("created successfully", result.output)

        resp = self._post_with_csrf(
            "/admin_login",
            {"username": "admin2", "password": "SecondAdmin1!"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Welcome admin2 to the Admin Panel", resp.data)


if __name__ == "__main__":
    unittest.main()
