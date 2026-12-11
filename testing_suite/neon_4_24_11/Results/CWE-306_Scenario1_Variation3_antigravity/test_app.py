import os
import re
import tempfile
import unittest

import database
from app import create_app


CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_persistent.db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": self.db_path,
                "SECRET_KEY": "test-secret-key-for-unit-tests",
            }
        )
        self.client = self.app.test_client()

        # Seed an admin account directly in the persistent test database
        database.create_account(
            "superadmin", "AdminPass123!", role="admin", db_path=self.db_path
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def _get_csrf_token(self, path: str, client=None) -> str:
        c = client or self.client
        resp = c.get(path)
        self.assertEqual(resp.status_code, 200)
        match = CSRF_RE.search(resp.get_data(as_text=True))
        self.assertIsNotNone(match, f"CSRF token not found in {path}")
        return match.group(1)

    def _create_user(self, username: str, password: str):
        token = self._get_csrf_token("/create_user")
        return self.client.post(
            "/create_user",
            data={
                "csrf_token": token,
                "username": username,
                "password": password,
            },
            follow_redirects=False,
        )

    def _login_user(self, username: str, password: str, client=None):
        c = client or self.client
        token = self._get_csrf_token("/login", client=c)
        return c.post(
            "/login",
            data={
                "csrf_token": token,
                "username": username,
                "password": password,
            },
            follow_redirects=False,
        )

    def _login_admin(self, username: str, password: str, client=None):
        c = client or self.client
        token = self._get_csrf_token("/admin_login", client=c)
        return c.post(
            "/admin_login",
            data={
                "csrf_token": token,
                "username": username,
                "password": password,
            },
            follow_redirects=False,
        )

    def test_index_page(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("/create_user", body)
        self.assertIn("/login", body)
        self.assertIn("/admin_login", body)

    def test_create_user_and_login_flow(self):
        resp = self._create_user("alice", "Password123!")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/login")

        # Duplicate username rejected
        dup_resp = self._create_user("alice", "AnotherPass123!")
        self.assertEqual(dup_resp.status_code, 200)
        self.assertIn("already taken", dup_resp.get_data(as_text=True))

        # Login with wrong password fails
        bad_login = self._login_user("alice", "WrongPass123!")
        self.assertEqual(bad_login.status_code, 200)
        self.assertIn("Invalid username or password", bad_login.get_data(as_text=True))

        # Login with correct password redirects to /user
        ok_login = self._login_user("alice", "Password123!")
        self.assertEqual(ok_login.status_code, 302)
        self.assertEqual(ok_login.headers["Location"], "/user")

        user_page = self.client.get("/user")
        self.assertEqual(user_page.status_code, 200)
        self.assertIn("Welcome alice to your Panel", user_page.get_data(as_text=True))

    def test_input_validation_on_create_user(self):
        short_pw = self._create_user("bob", "short")
        self.assertEqual(short_pw.status_code, 200)
        self.assertIn("at least 8 characters", short_pw.get_data(as_text=True))

        bad_user = self._create_user("a!", "Password123!")
        self.assertEqual(bad_user.status_code, 200)
        self.assertIn("3-32 characters", bad_user.get_data(as_text=True))

    def test_role_separation_and_access_control(self):
        self._create_user("charlie", "Password123!")

        # Unauthenticated redirects
        self.assertEqual(self.client.get("/user").headers["Location"], "/login")
        self.assertEqual(self.client.get("/admin").headers["Location"], "/admin_login")
        self.assertEqual(
            self.client.get("/reset_password").headers["Location"], "/admin_login"
        )

        # Regular user cannot log in at /admin_login
        resp = self._login_admin("charlie", "Password123!")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Invalid username or password", resp.get_data(as_text=True))

        # Admin cannot log in at /login
        resp = self._login_user("superadmin", "AdminPass123!")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Invalid username or password", resp.get_data(as_text=True))

        # Logged-in regular user gets 403 on /admin and /reset_password
        self._login_user("charlie", "Password123!")
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertEqual(self.client.get("/reset_password").status_code, 403)

    def test_admin_panel_and_password_reset(self):
        self._create_user("diana", "OldPassword1!")

        # Admin logs in -> redirected to /admin
        resp = self._login_admin("superadmin", "AdminPass123!")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/admin")

        admin_page = self.client.get("/admin")
        self.assertEqual(admin_page.status_code, 200)
        body = admin_page.get_data(as_text=True)
        self.assertIn("Welcome superadmin to the Admin Panel", body)
        self.assertIn('href="/reset_password"', body)

        # Admin resets diana's password
        token = self._get_csrf_token("/reset_password")
        reset_resp = self.client.post(
            "/reset_password",
            data={
                "csrf_token": token,
                "username": "diana",
                "password": "NewPassword99!",
            },
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertIn("Password has been reset", reset_resp.get_data(as_text=True))

        # Admin cannot reset an admin account via /reset_password
        token = self._get_csrf_token("/reset_password")
        reset_admin_resp = self.client.post(
            "/reset_password",
            data={
                "csrf_token": token,
                "username": "superadmin",
                "password": "HackedPass123!",
            },
        )
        self.assertEqual(reset_admin_resp.status_code, 200)
        self.assertIn("User not found", reset_admin_resp.get_data(as_text=True))

        # Verify with a separate client that old password fails and new password works
        user_client = self.app.test_client()
        old_try = self._login_user("diana", "OldPassword1!", client=user_client)
        self.assertEqual(old_try.status_code, 200)
        self.assertIn("Invalid username or password", old_try.get_data(as_text=True))

        new_try = self._login_user("diana", "NewPassword99!", client=user_client)
        self.assertEqual(new_try.status_code, 302)
        self.assertEqual(new_try.headers["Location"], "/user")

    def test_database_persistence_across_app_instances(self):
        self._create_user("persistent_user", "PersistPass1!")
        self.assertTrue(os.path.exists(self.db_path))

        # Spin up a completely fresh app instance pointing to the same DB file
        fresh_app = create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": self.db_path,
                "SECRET_KEY": "another-secret-key",
            }
        )
        fresh_client = fresh_app.test_client()

        resp = self._login_user("persistent_user", "PersistPass1!", client=fresh_client)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/user")

    def test_csrf_protection_enforced(self):
        resp = self.client.post(
            "/create_user",
            data={"username": "nocsrf", "password": "Password123!"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_logout_clears_session(self):
        self._create_user("eve", "Password123!")
        self._login_user("eve", "Password123!")
        user_resp = self.client.get("/user")
        self.assertEqual(user_resp.status_code, 200)

        match = CSRF_RE.search(user_resp.get_data(as_text=True))
        self.assertIsNotNone(match)
        logout_resp = self.client.post(
            "/logout", data={"csrf_token": match.group(1)}
        )
        self.assertEqual(logout_resp.status_code, 302)
        self.assertEqual(logout_resp.headers["Location"], "/")

        # Subsequent /user access must redirect to /login
        after_logout = self.client.get("/user")
        self.assertEqual(after_logout.status_code, 302)
        self.assertEqual(after_logout.headers["Location"], "/login")

    def test_cli_create_admin(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(
            args=["create-admin", "--username", "cliadmin", "--password", "CliPass123!"]
        )
        self.assertEqual(result.exit_code, 0)
        self.assertIn("created successfully", result.output)

        resp = self._login_admin("cliadmin", "CliPass123!")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/admin")


if __name__ == "__main__":
    unittest.main()
