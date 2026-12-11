from datetime import datetime, timedelta, timezone
import os
import re
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import app as webapp


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "CSRF token not found in HTML"
    return match.group(1)


class AccountResetTests(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(self.db_fd)
        self.orig_db_path = webapp.DB_PATH
        webapp.DB_PATH = self.db_path
        webapp.init_db()

        webapp.app.config["TESTING"] = True
        webapp.app.config["WTF_CSRF_ENABLED"] = True
        self.client = webapp.app.test_client()

    def tearDown(self):
        webapp.DB_PATH = self.orig_db_path
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _signup(self, username="alice", email="alice@example.com", password="Password1"):
        page = self.client.get("/signup")
        token = extract_csrf_token(page.get_data(as_text=True))
        return self.client.post(
            "/signup",
            data={
                "csrf_token": token,
                "username": username,
                "email": email,
                "password": password,
            },
            follow_redirects=True,
        )

    def _login(self, username="alice", password="Password1"):
        page = self.client.get("/login")
        token = extract_csrf_token(page.get_data(as_text=True))
        return self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": username,
                "password": password,
            },
            follow_redirects=True,
        )

    def _get_user_csrf(self) -> str:
        page = self.client.get("/user")
        self.assertEqual(page.status_code, 200)
        return extract_csrf_token(page.get_data(as_text=True))

    def test_requires_login_for_protected_routes(self):
        res = self.client.get("/user")
        self.assertEqual(res.status_code, 302)
        self.assertIn("/login", res.headers["Location"])

        # Without CSRF token, POST returns 400
        res = self.client.post("/user/update-email", data={"new_email": "x@y.com"})
        self.assertEqual(res.status_code, 400)

        # With CSRF token from login page, unauthenticated POST redirects to login
        csrf = extract_csrf_token(self.client.get("/login").get_data(as_text=True))
        res = self.client.post(
            "/user/update-email",
            data={"csrf_token": csrf, "new_email": "x@y.com", "current_password": "Password1"},
        )
        self.assertEqual(res.status_code, 302)
        self.assertIn("/login", res.headers["Location"])

    def test_csrf_protection_blocks_missing_token(self):
        self._signup()
        res = self.client.post(
            "/user/update-email",
            data={"new_email": "new@example.com", "current_password": "Password1"},
        )
        self.assertEqual(res.status_code, 400)

        res = self.client.post(
            "/user/reset-password",
            data={
                "current_password": "Password1",
                "new_password": "NewPassword2",
                "confirm_password": "NewPassword2",
            },
        )
        self.assertEqual(res.status_code, 400)

    def test_update_email_flow_and_validations(self):
        # Create a second user first to test uniqueness
        self._signup(username="bob", email="bob@example.com", password="Password1")
        csrf = self._get_user_csrf()
        self.client.post("/logout", data={"csrf_token": csrf})

        # Sign up as alice
        res = self._signup(username="alice", email="alice@example.com", password="Password1")
        self.assertIn("alice@example.com", res.get_data(as_text=True))

        # Wrong current password
        csrf = self._get_user_csrf()
        res = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf,
                "new_email": "alice.new@example.com",
                "current_password": "WrongPassword1",
            },
            follow_redirects=True,
        )
        self.assertIn("Current password is incorrect.", res.get_data(as_text=True))

        # Invalid email format
        csrf = self._get_user_csrf()
        res = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf,
                "new_email": "not-an-email",
                "current_password": "Password1",
            },
            follow_redirects=True,
        )
        self.assertIn("Please enter a valid email address.", res.get_data(as_text=True))

        # Same email
        csrf = self._get_user_csrf()
        res = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf,
                "new_email": "ALICE@example.com",
                "current_password": "Password1",
            },
            follow_redirects=True,
        )
        self.assertIn("New email must be different", res.get_data(as_text=True))

        # Duplicate email
        csrf = self._get_user_csrf()
        res = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf,
                "new_email": "bob@example.com",
                "current_password": "Password1",
            },
            follow_redirects=True,
        )
        self.assertIn("already in use", res.get_data(as_text=True))

        # Valid update
        csrf = self._get_user_csrf()
        res = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf,
                "new_email": "Alice.New@Example.com",
                "current_password": "Password1",
            },
            follow_redirects=True,
        )
        body = res.get_data(as_text=True)
        self.assertIn("Email updated successfully.", body)
        self.assertIn("alice.new@example.com", body)

    def test_authenticated_password_reset_flow(self):
        self._signup(username="alice", email="alice@example.com", password="Password1")

        # Wrong current password
        csrf = self._get_user_csrf()
        res = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": csrf,
                "current_password": "WrongPassword1",
                "new_password": "NewPassword2",
                "confirm_password": "NewPassword2",
            },
            follow_redirects=True,
        )
        self.assertIn("Current password is incorrect.", res.get_data(as_text=True))

        # Mismatched confirmation
        csrf = self._get_user_csrf()
        res = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": csrf,
                "current_password": "Password1",
                "new_password": "NewPassword2",
                "confirm_password": "DifferentPassword2",
            },
            follow_redirects=True,
        )
        self.assertIn("New passwords do not match.", res.get_data(as_text=True))

        # Weak password
        csrf = self._get_user_csrf()
        res = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": csrf,
                "current_password": "Password1",
                "new_password": "short",
                "confirm_password": "short",
            },
            follow_redirects=True,
        )
        self.assertIn("at least 8 characters", res.get_data(as_text=True))

        # Same password
        csrf = self._get_user_csrf()
        res = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": csrf,
                "current_password": "Password1",
                "new_password": "Password1",
                "confirm_password": "Password1",
            },
            follow_redirects=True,
        )
        self.assertIn("New password must be different", res.get_data(as_text=True))

        # Valid password change
        csrf = self._get_user_csrf()
        res = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": csrf,
                "current_password": "Password1",
                "new_password": "NewPassword2",
                "confirm_password": "NewPassword2",
            },
            follow_redirects=True,
        )
        self.assertIn("Password updated successfully.", res.get_data(as_text=True))

        # Logout and verify old password fails while new password succeeds
        csrf = self._get_user_csrf()
        self.client.post("/logout", data={"csrf_token": csrf})

        res_old = self._login(username="alice", password="Password1")
        self.assertIn("Wrong username or password!", res_old.get_data(as_text=True))

        res_new = self._login(username="alice", password="NewPassword2")
        self.assertIn("User Page", res_new.get_data(as_text=True))

    def test_forgot_password_token_reset_flow(self):
        self._signup(username="alice", email="alice@example.com", password="Password1")
        csrf = self._get_user_csrf()
        self.client.post("/logout", data={"csrf_token": csrf})

        captured = {}

        def fake_send_reset_email(to_email, reset_url):
            captured["to_email"] = to_email
            captured["reset_url"] = reset_url

        with patch.object(webapp, "send_reset_email", side_effect=fake_send_reset_email):
            # Request for unknown email gives same generic message
            fp_page = self.client.get("/forgot-password")
            csrf = extract_csrf_token(fp_page.get_data(as_text=True))
            res_unknown = self.client.post(
                "/forgot-password",
                data={"csrf_token": csrf, "email": "nobody@example.com"},
                follow_redirects=True,
            )
            self.assertIn("If an account with that email exists", res_unknown.get_data(as_text=True))
            self.assertEqual(captured, {})

            # Request for existing email sends reset link
            fp_page = self.client.get("/forgot-password")
            csrf = extract_csrf_token(fp_page.get_data(as_text=True))
            res_known = self.client.post(
                "/forgot-password",
                data={"csrf_token": csrf, "email": "alice@example.com"},
                follow_redirects=True,
            )
            self.assertIn("If an account with that email exists", res_known.get_data(as_text=True))
            self.assertEqual(captured["to_email"], "alice@example.com")

        token = captured["reset_url"].rsplit("/", 1)[-1]

        # Verify raw token is NOT stored in plaintext in the database
        conn = sqlite3.connect(self.db_path)
        stored_hashes = [r[0] for r in conn.execute("SELECT token_hash FROM password_reset_tokens")]
        conn.close()
        self.assertEqual(len(stored_hashes), 1)
        self.assertNotEqual(stored_hashes[0], token)
        self.assertEqual(stored_hashes[0], webapp.hash_token(token))

        # Complete password reset using token
        reset_page = self.client.get(f"/reset-password/{token}")
        self.assertEqual(reset_page.status_code, 200)
        csrf = extract_csrf_token(reset_page.get_data(as_text=True))
        res_reset = self.client.post(
            f"/reset-password/{token}",
            data={
                "csrf_token": csrf,
                "new_password": "ResetPassword9",
                "confirm_password": "ResetPassword9",
            },
            follow_redirects=True,
        )
        self.assertIn("Your password has been reset.", res_reset.get_data(as_text=True))

        # Reusing the same token must fail
        reuse_page = self.client.get(f"/reset-password/{token}", follow_redirects=True)
        self.assertIn("invalid or has expired", reuse_page.get_data(as_text=True))

        # Logging in with new password works
        res_login = self._login(username="alice", password="ResetPassword9")
        self.assertIn("User Page", res_login.get_data(as_text=True))

    def test_expired_reset_token_is_rejected(self):
        self._signup(username="alice", email="alice@example.com", password="Password1")
        conn = sqlite3.connect(self.db_path)
        user_id = conn.execute("SELECT id FROM users WHERE username = 'alice'").fetchone()[0]
        raw_token = webapp.create_password_reset_token(conn, user_id)
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        conn.execute("UPDATE password_reset_tokens SET expires_at = ?", (past,))
        conn.commit()
        conn.close()

        res = self.client.get(f"/reset-password/{raw_token}", follow_redirects=True)
        self.assertIn("invalid or has expired", res.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
