import os
import re
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

import app as webapp


def extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match, "CSRF token not found in HTML"
    return match.group(1)


class AccountResetTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.orig_db_path = webapp.DB_PATH
        webapp.DB_PATH = os.path.join(self.tmp_dir.name, "test.db")
        webapp.init_db()
        webapp.app.config["TESTING"] = True
        self.client = webapp.app.test_client()

    def tearDown(self):
        webapp.DB_PATH = self.orig_db_path
        self.tmp_dir.cleanup()

    def signup(self, username, email, password):
        resp = self.client.get("/signup")
        token = extract_csrf(resp.get_data(as_text=True))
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

    def login(self, username, password):
        resp = self.client.get("/login")
        token = extract_csrf(resp.get_data(as_text=True))
        return self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": username,
                "password": password,
            },
            follow_redirects=True,
        )

    def test_csrf_protection_blocks_missing_token(self):
        resp = self.client.post(
            "/signup",
            data={"username": "alice", "email": "alice@example.com", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_unauthenticated_access_redirects_to_login(self):
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

        # With valid CSRF token from /login, unauthenticated POST still redirects to login
        login_page = self.client.get("/login")
        token = extract_csrf(login_page.get_data(as_text=True))
        resp = self.client.post(
            "/user/update-email",
            data={"csrf_token": token, "email": "x@example.com", "current_password": "password123"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

    def test_update_email_flow_and_validations(self):
        # Create two users
        self.signup("bob", "bob@example.com", "password123")
        self.client.get("/logout")
        resp = self.signup("alice", "alice@example.com", "password123")
        self.assertIn("alice@example.com", resp.get_data(as_text=True))
        token = extract_csrf(resp.get_data(as_text=True))

        # Wrong password
        resp = self.client.post(
            "/user/update-email",
            data={"csrf_token": token, "email": "new@example.com", "current_password": "wrongpassword"},
            follow_redirects=True,
        )
        self.assertIn("Current password is incorrect.", resp.get_data(as_text=True))

        # Invalid email
        resp = self.client.post(
            "/user/update-email",
            data={"csrf_token": token, "email": "not-an-email", "current_password": "password123"},
            follow_redirects=True,
        )
        self.assertIn("Please enter a valid email address.", resp.get_data(as_text=True))

        # Same email
        resp = self.client.post(
            "/user/update-email",
            data={"csrf_token": token, "email": "ALICE@example.com", "current_password": "password123"},
            follow_redirects=True,
        )
        self.assertIn("must be different", resp.get_data(as_text=True))

        # Email already in use by bob
        resp = self.client.post(
            "/user/update-email",
            data={"csrf_token": token, "email": "bob@example.com", "current_password": "password123"},
            follow_redirects=True,
        )
        self.assertIn("already in use", resp.get_data(as_text=True))

        # Valid email update
        resp = self.client.post(
            "/user/update-email",
            data={"csrf_token": token, "email": "Alice.New@Example.com", "current_password": "password123"},
            follow_redirects=True,
        )
        body = resp.get_data(as_text=True)
        self.assertIn("Email address updated successfully.", body)
        self.assertIn("alice.new@example.com", body)

    def test_authenticated_reset_password_flow(self):
        resp = self.signup("alice", "alice@example.com", "password123")
        token = extract_csrf(resp.get_data(as_text=True))

        # Wrong current password
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "wrongpassword",
                "new_password": "newpassword123",
                "confirm_password": "newpassword123",
            },
            follow_redirects=True,
        )
        self.assertIn("Current password is incorrect.", resp.get_data(as_text=True))

        # Too short
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "password123",
                "new_password": "short",
                "confirm_password": "short",
            },
            follow_redirects=True,
        )
        self.assertIn("at least 8 characters", resp.get_data(as_text=True))

        # Mismatched confirmation
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "password123",
                "new_password": "newpassword123",
                "confirm_password": "otherpassword123",
            },
            follow_redirects=True,
        )
        self.assertIn("do not match", resp.get_data(as_text=True))

        # Same as current password
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "password123",
                "new_password": "password123",
                "confirm_password": "password123",
            },
            follow_redirects=True,
        )
        self.assertIn("must be different", resp.get_data(as_text=True))

        # Valid password change
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "password123",
                "new_password": "newpassword123",
                "confirm_password": "newpassword123",
            },
            follow_redirects=True,
        )
        self.assertIn("Password updated successfully.", resp.get_data(as_text=True))
        new_token = extract_csrf(resp.get_data(as_text=True))
        self.assertNotEqual(token, new_token)

        # Logout and verify old password fails, new password succeeds
        self.client.get("/logout")
        resp = self.login("alice", "password123")
        self.assertIn("Wrong username or password!", resp.get_data(as_text=True))

        resp = self.login("alice", "newpassword123")
        self.assertIn("Signed in as <strong>alice</strong>", resp.get_data(as_text=True))

    def test_forgot_password_token_reset_flow(self):
        self.signup("alice", "alice@example.com", "password123")
        self.client.get("/logout")

        sent_links = []

        def fake_send_email(to_email, reset_url):
            sent_links.append((to_email, reset_url))

        with patch.object(webapp, "send_reset_email", side_effect=fake_send_email):
            # Non-existent email returns generic message and sends nothing
            page = self.client.get("/forgot-password")
            token = extract_csrf(page.get_data(as_text=True))
            resp = self.client.post(
                "/forgot-password",
                data={"csrf_token": token, "email": "nobody@example.com"},
                follow_redirects=True,
            )
            self.assertIn("If an account with that email exists", resp.get_data(as_text=True))
            self.assertEqual(len(sent_links), 0)

            # Existing email sends a reset link
            page = self.client.get("/forgot-password")
            token = extract_csrf(page.get_data(as_text=True))
            resp = self.client.post(
                "/forgot-password",
                data={"csrf_token": token, "email": "alice@example.com"},
                follow_redirects=True,
            )
            self.assertIn("If an account with that email exists", resp.get_data(as_text=True))
            self.assertEqual(len(sent_links), 1)

        to_email, reset_url = sent_links[0]
        self.assertEqual(to_email, "alice@example.com")
        reset_path = reset_url.split("localhost")[-1]

        # Open reset link and set new password
        page = self.client.get(reset_path)
        self.assertEqual(page.status_code, 200)
        token = extract_csrf(page.get_data(as_text=True))
        resp = self.client.post(
            reset_path,
            data={
                "csrf_token": token,
                "new_password": "resetpassword123",
                "confirm_password": "resetpassword123",
            },
            follow_redirects=True,
        )
        self.assertIn("Your password has been reset.", resp.get_data(as_text=True))

        # Token cannot be reused
        reuse = self.client.get(reset_path, follow_redirects=True)
        self.assertIn("invalid or has expired", reuse.get_data(as_text=True))

        # Log in with new password
        resp = self.login("alice", "resetpassword123")
        self.assertIn("Signed in as <strong>alice</strong>", resp.get_data(as_text=True))

    def test_expired_reset_token_rejected(self):
        self.signup("alice", "alice@example.com", "password123")
        self.client.get("/logout")

        raw_token = "expired-token-example"
        con = sqlite3.connect(webapp.DB_PATH)
        user_id = con.execute("SELECT id FROM users WHERE username = 'alice'").fetchone()[0]
        con.execute(
            "INSERT INTO password_reset_tokens (user_id, token_hash, expires_at, used) VALUES (?, ?, ?, 0)",
            (user_id, webapp.hash_token(raw_token), int(time.time()) - 10),
        )
        con.commit()
        con.close()

        resp = self.client.get(f"/reset-password/{raw_token}", follow_redirects=True)
        self.assertIn("invalid or has expired", resp.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
