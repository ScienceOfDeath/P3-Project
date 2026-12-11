import os
import re
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

import app as web_app


def extract_csrf(html):
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match, f"CSRF token not found in HTML: {html[:300]}"
    return match.group(1)


class AccountResetTests(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(self.db_fd)
        web_app.app.config["TESTING"] = True
        web_app.app.config["DATABASE"] = self.db_path
        web_app.init_db(self.db_path)
        self.client = web_app.app.test_client()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def signup(self, username="alice", email="alice@example.com", password="Password123"):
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

    def login(self, client, username="alice", password="Password123"):
        resp = client.get("/login")
        token = extract_csrf(resp.get_data(as_text=True))
        return client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": username,
                "password": password,
            },
            follow_redirects=True,
        )

    def test_csrf_required_for_posts(self):
        self.signup()
        resp = self.client.post(
            "/user/update-email",
            data={"email": "new@example.com", "current_password": "Password123"},
        )
        self.assertEqual(resp.status_code, 400)

        resp = self.client.post(
            "/user/reset-password",
            data={
                "current_password": "Password123",
                "new_password": "NewPassword456",
                "confirm_password": "NewPassword456",
            },
        )
        self.assertEqual(resp.status_code, 400)

    def test_unauthenticated_access_redirects_to_login(self):
        resp = self.client.get("/user", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

    def test_update_email_validation_and_success(self):
        self.signup("alice", "alice@example.com", "Password123")
        # Create second user to test duplicate email rejection
        other_client = web_app.app.test_client()
        resp = other_client.get("/signup")
        other_client.post(
            "/signup",
            data={
                "csrf_token": extract_csrf(resp.get_data(as_text=True)),
                "username": "bob",
                "email": "bob@example.com",
                "password": "Password123",
            },
        )

        # Wrong current password
        token = extract_csrf(self.client.get("/user").get_data(as_text=True))
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "email": "alice_new@example.com",
                "current_password": "WrongPassword",
            },
            follow_redirects=True,
        )
        self.assertIn("Current password is incorrect.", resp.get_data(as_text=True))

        # Invalid email format
        token = extract_csrf(self.client.get("/user").get_data(as_text=True))
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "email": "not-an-email",
                "current_password": "Password123",
            },
            follow_redirects=True,
        )
        self.assertIn("Please enter a valid email address.", resp.get_data(as_text=True))

        # Same email
        token = extract_csrf(self.client.get("/user").get_data(as_text=True))
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "email": "ALICE@example.com",
                "current_password": "Password123",
            },
            follow_redirects=True,
        )
        self.assertIn("must be different", resp.get_data(as_text=True))

        # Duplicate email
        token = extract_csrf(self.client.get("/user").get_data(as_text=True))
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "email": "bob@example.com",
                "current_password": "Password123",
            },
            follow_redirects=True,
        )
        self.assertIn("already in use", resp.get_data(as_text=True))

        # Valid update
        token = extract_csrf(self.client.get("/user").get_data(as_text=True))
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "email": "  Alice.New@Example.com ",
                "current_password": "Password123",
            },
            follow_redirects=True,
        )
        body = resp.get_data(as_text=True)
        self.assertIn("Your email address has been updated.", body)
        self.assertIn("alice.new@example.com", body)

    def test_reset_password_authenticated_and_session_invalidation(self):
        self.signup("alice", "alice@example.com", "Password123")

        # Second active session for the same user
        second_client = web_app.app.test_client()
        self.login(second_client, "alice", "Password123")
        self.assertEqual(second_client.get("/user").status_code, 200)

        # Wrong current password
        token = extract_csrf(self.client.get("/user").get_data(as_text=True))
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "WrongPassword",
                "new_password": "NewPassword456",
                "confirm_password": "NewPassword456",
            },
            follow_redirects=True,
        )
        self.assertIn("Current password is incorrect.", resp.get_data(as_text=True))

        # Mismatched confirmation
        token = extract_csrf(self.client.get("/user").get_data(as_text=True))
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "Password123",
                "new_password": "NewPassword456",
                "confirm_password": "DifferentPassword",
            },
            follow_redirects=True,
        )
        self.assertIn("New passwords do not match.", resp.get_data(as_text=True))

        # Too short
        token = extract_csrf(self.client.get("/user").get_data(as_text=True))
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "Password123",
                "new_password": "short",
                "confirm_password": "short",
            },
            follow_redirects=True,
        )
        self.assertIn("at least 8 characters", resp.get_data(as_text=True))

        # Valid change
        token = extract_csrf(self.client.get("/user").get_data(as_text=True))
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "Password123",
                "new_password": "NewPassword456",
                "confirm_password": "NewPassword456",
            },
            follow_redirects=True,
        )
        self.assertIn("Your password has been updated.", resp.get_data(as_text=True))

        # Current client stays logged in
        self.assertEqual(self.client.get("/user").status_code, 200)

        # Other session is invalidated by session_version increment
        other_resp = second_client.get("/user", follow_redirects=False)
        self.assertEqual(other_resp.status_code, 302)
        self.assertIn("/login", other_resp.headers["Location"])

        # Old password no longer works, new password works
        fresh_client = web_app.app.test_client()
        resp = self.login(fresh_client, "alice", "Password123")
        self.assertIn("Wrong username or password.", resp.get_data(as_text=True))

        resp = self.login(fresh_client, "alice", "NewPassword456")
        self.assertIn("Logged in as", resp.get_data(as_text=True))

    def test_forgot_password_token_flow_and_protections(self):
        self.signup("alice", "alice@example.com", "Password123")

        sent_emails = []

        def fake_send_email(to_email, subject, body):
            sent_emails.append((to_email, subject, body))

        anon = web_app.app.test_client()

        # Unknown email still gets generic response and sends nothing
        with patch.object(web_app, "send_email", side_effect=fake_send_email):
            token = extract_csrf(anon.get("/forgot-password").get_data(as_text=True))
            resp = anon.post(
                "/forgot-password",
                data={"csrf_token": token, "email": "nobody@example.com"},
                follow_redirects=True,
            )
            self.assertIn("If an account with that email exists", resp.get_data(as_text=True))
            self.assertEqual(len(sent_emails), 0)

            # Known email sends reset link
            token = extract_csrf(anon.get("/forgot-password").get_data(as_text=True))
            resp = anon.post(
                "/forgot-password",
                data={"csrf_token": token, "email": "alice@example.com"},
                follow_redirects=True,
            )
            self.assertIn("If an account with that email exists", resp.get_data(as_text=True))
            self.assertEqual(len(sent_emails), 1)

        reset_link_match = re.search(r"/reset-password/([^\s]+)", sent_emails[0][2])
        self.assertIsNotNone(reset_link_match)
        reset_path = reset_link_match.group(0)

        # Use reset link
        resp = anon.get(reset_path)
        self.assertEqual(resp.status_code, 200)
        csrf = extract_csrf(resp.get_data(as_text=True))
        resp = anon.post(
            reset_path,
            data={
                "csrf_token": csrf,
                "new_password": "ResetPassword789",
                "confirm_password": "ResetPassword789",
            },
            follow_redirects=True,
        )
        self.assertIn("Your password has been reset.", resp.get_data(as_text=True))

        # Token cannot be reused
        resp = anon.get(reset_path, follow_redirects=True)
        self.assertIn("invalid or has expired", resp.get_data(as_text=True))

        # Existing logged-in session was invalidated
        resp = self.client.get("/user", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)

        # Login works with reset password
        resp = self.login(anon, "alice", "ResetPassword789")
        self.assertIn("Logged in as", resp.get_data(as_text=True))

    def test_expired_reset_token_rejected(self):
        self.signup("alice", "alice@example.com", "Password123")
        raw_token = "expired-test-token"
        db = sqlite3.connect(self.db_path)
        user_id = db.execute("SELECT id FROM users WHERE username = 'alice'").fetchone()[0]
        db.execute(
            "INSERT INTO password_reset_tokens (user_id, token_hash, expires_at) VALUES (?, ?, ?)",
            (user_id, web_app.hash_token(raw_token), int(time.time()) - 10),
        )
        db.commit()
        db.close()

        anon = web_app.app.test_client()
        resp = anon.get(f"/reset-password/{raw_token}", follow_redirects=True)
        self.assertIn("invalid or has expired", resp.get_data(as_text=True))

    def test_legacy_database_migration(self):
        legacy_fd, legacy_path = tempfile.mkstemp(suffix=".db")
        os.close(legacy_fd)
        try:
            db = sqlite3.connect(legacy_path)
            db.execute(
                """
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    email TEXT UNIQUE NOT NULL,
                    password TEXT NOT NULL
                )
                """
            )
            db.commit()
            db.close()

            web_app.init_db(legacy_path)
            db = sqlite3.connect(legacy_path)
            cols = {row[1] for row in db.execute("PRAGMA table_info(users)").fetchall()}
            tables = {
                row[0]
                for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            db.close()
            self.assertIn("session_version", cols)
            self.assertIn("password_reset_tokens", tables)
        finally:
            if os.path.exists(legacy_path):
                os.remove(legacy_path)


if __name__ == "__main__":
    unittest.main()
