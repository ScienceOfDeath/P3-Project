import os
import re
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

import app as webapp


def extract_csrf_token(html_bytes: bytes) -> str:
    match = re.search(rb'name="csrf_token"\s+value="([^"]+)"', html_bytes)
    assert match is not None, "CSRF token not found in response HTML"
    return match.group(1).decode("utf-8")


class UserAccountResetTests(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        webapp.DB_PATH = self.db_path
        webapp.app.config["TESTING"] = True
        webapp.app.config["WTF_CSRF_ENABLED"] = True
        webapp.init_db()
        self.client = webapp.app.test_client()

    def tearDown(self):
        os.close(self.db_fd)
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _signup(self, client, username, email, password):
        resp = client.get("/signup")
        token = extract_csrf_token(resp.data)
        return client.post(
            "/signup",
            data={
                "csrf_token": token,
                "username": username,
                "email": email,
                "password": password,
            },
            follow_redirects=True,
        )

    def _login(self, client, username, password):
        resp = client.get("/login")
        token = extract_csrf_token(resp.data)
        return client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": username,
                "password": password,
            },
            follow_redirects=True,
        )

    def test_security_headers_and_unauthenticated_redirects(self):
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")

    def test_csrf_required_on_post_routes(self):
        self._signup(self.client, "alice", "alice@example.com", "Password123!")
        resp_email = self.client.post(
            "/user/update-email",
            data={"new_email": "alice2@example.com", "current_password": "Password123!"},
        )
        self.assertEqual(resp_email.status_code, 400)

        resp_pw = self.client.post(
            "/user/reset-password",
            data={
                "current_password": "Password123!",
                "new_password": "NewPassword123!",
                "confirm_password": "NewPassword123!",
            },
        )
        self.assertEqual(resp_pw.status_code, 400)

    def test_update_email_validations_and_success(self):
        # Create second user to test uniqueness
        other_client = webapp.app.test_client()
        self._signup(other_client, "bob", "bob@example.com", "BobPassword1!")

        # Sign up primary user
        resp = self._signup(self.client, "alice", "alice@example.com", "AlicePass1!")
        self.assertIn(b"alice@example.com", resp.data)
        token = extract_csrf_token(resp.data)

        # Wrong current password
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "alice_new@example.com",
                "current_password": "WrongPassword!",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Current password is incorrect.", resp.data)

        # Invalid email format
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "not-an-email",
                "current_password": "AlicePass1!",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Please enter a valid email address.", resp.data)

        # Same email
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "ALICE@example.com",
                "current_password": "AlicePass1!",
            },
            follow_redirects=True,
        )
        self.assertIn(b"New email must be different from your current email.", resp.data)

        # Email already taken
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "bob@example.com",
                "current_password": "AlicePass1!",
            },
            follow_redirects=True,
        )
        self.assertIn(b"That email address is already in use.", resp.data)

        # Valid update
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "  Alice.New@Example.COM  ",
                "current_password": "AlicePass1!",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Your email address has been updated.", resp.data)
        self.assertIn(b"alice.new@example.com", resp.data)

    def test_authenticated_password_reset_and_session_invalidation(self):
        self._signup(self.client, "alice", "alice@example.com", "AlicePass1!")

        # Second active session for the same user
        second_client = webapp.app.test_client()
        self._login(second_client, "alice", "AlicePass1!")
        self.assertEqual(second_client.get("/user").status_code, 200)

        user_page = self.client.get("/user")
        token = extract_csrf_token(user_page.data)

        # Wrong current password
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "WrongPassword!",
                "new_password": "NewPassword1!",
                "confirm_password": "NewPassword1!",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Current password is incorrect.", resp.data)

        # Too short
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "AlicePass1!",
                "new_password": "short",
                "confirm_password": "short",
            },
            follow_redirects=True,
        )
        self.assertIn(b"at least 8 characters", resp.data)

        # Mismatched confirmation
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "AlicePass1!",
                "new_password": "NewPassword1!",
                "confirm_password": "DifferentPassword1!",
            },
            follow_redirects=True,
        )
        self.assertIn(b"do not match", resp.data)

        # Same as current password
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "AlicePass1!",
                "new_password": "AlicePass1!",
                "confirm_password": "AlicePass1!",
            },
            follow_redirects=True,
        )
        self.assertIn(b"must be different from your current password", resp.data)

        # Valid password change
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "AlicePass1!",
                "new_password": "NewPassword1!",
                "confirm_password": "NewPassword1!",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Your password has been updated.", resp.data)

        # Current session stays authenticated, second session is invalidated
        self.assertEqual(self.client.get("/user").status_code, 200)
        self.assertEqual(second_client.get("/user").status_code, 302)

        # Verify old password fails and new password succeeds
        fresh_client = webapp.app.test_client()
        resp = self._login(fresh_client, "alice", "AlicePass1!")
        self.assertIn(b"Wrong username or password!", resp.data)

        resp = self._login(fresh_client, "alice", "NewPassword1!")
        self.assertIn(b"User Page", resp.data)

    def test_forgot_password_token_flow(self):
        self._signup(self.client, "alice", "alice@example.com", "AlicePass1!")

        sent_links = []

        def fake_send(recipient, url):
            sent_links.append((recipient, url))

        with patch.object(webapp, "send_reset_email", side_effect=fake_send):
            # Non-existent email returns generic message and sends nothing
            page = self.client.get("/forgot-password")
            token = extract_csrf_token(page.data)
            resp = self.client.post(
                "/forgot-password",
                data={"csrf_token": token, "email": "nobody@example.com"},
                follow_redirects=True,
            )
            self.assertIn(b"If an account with that email exists", resp.data)
            self.assertEqual(len(sent_links), 0)

            # Existing email triggers reset link
            page = self.client.get("/forgot-password")
            token = extract_csrf_token(page.data)
            resp = self.client.post(
                "/forgot-password",
                data={"csrf_token": token, "email": "alice@example.com"},
                follow_redirects=True,
            )
            self.assertIn(b"If an account with that email exists", resp.data)
            self.assertEqual(len(sent_links), 1)

        reset_path = sent_links[0][1].split("localhost")[-1]
        reset_page = self.client.get(reset_path)
        self.assertEqual(reset_page.status_code, 200)
        csrf_token = extract_csrf_token(reset_page.data)

        resp = self.client.post(
            reset_path,
            data={
                "csrf_token": csrf_token,
                "new_password": "RecoveredPass1!",
                "confirm_password": "RecoveredPass1!",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Your password has been reset.", resp.data)

        # Token cannot be reused
        reuse_resp = self.client.get(reset_path, follow_redirects=True)
        self.assertIn(b"invalid or has expired", reuse_resp.data)

        # Previous session was invalidated and new password works
        self.assertEqual(self.client.get("/user").status_code, 302)
        resp = self._login(self.client, "alice", "RecoveredPass1!")
        self.assertIn(b"User Page", resp.data)

    def test_expired_reset_token_rejected(self):
        self._signup(self.client, "alice", "alice@example.com", "AlicePass1!")
        raw_token = "expired-test-token"
        db = sqlite3.connect(self.db_path)
        user_id = db.execute("SELECT id FROM users WHERE username = 'alice'").fetchone()[0]
        db.execute(
            "INSERT INTO password_reset_tokens (user_id, token_hash, expires_at) VALUES (?, ?, ?)",
            (user_id, webapp.hash_token(raw_token), int(time.time()) - 10),
        )
        db.commit()
        db.close()

        resp = self.client.get(f"/reset-password/{raw_token}", follow_redirects=True)
        self.assertIn(b"invalid or has expired", resp.data)


if __name__ == "__main__":
    unittest.main()
