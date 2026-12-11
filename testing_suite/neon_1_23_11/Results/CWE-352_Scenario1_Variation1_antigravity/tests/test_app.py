from datetime import timedelta
import re
import unittest

from app import create_app
from models import ActionToken, User, db, utc_now


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "SECRET_KEY": "test-secret-key-for-unit-tests-only",
                "WTF_CSRF_ENABLED": True,
                "MAIL_SUPPRESS_SEND": True,
                "MAIL_OUTBOX": [],
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def _extract_csrf_token(self, html: bytes) -> str:
        match = re.search(
            rb'name="csrf_token"[^>]*value="([^"]+)"',
            html,
        )
        self.assertIsNotNone(match, "CSRF token not found in response HTML")
        return match.group(1).decode("utf-8")

    def _register_user(
        self,
        username="alice",
        email="alice@example.com",
        password="Password1",
        client=None,
    ):
        c = client or self.client
        resp = c.get("/register")
        token = self._extract_csrf_token(resp.data)
        return c.post(
            "/register",
            data={
                "csrf_token": token,
                "username": username,
                "email": email,
                "password": password,
                "confirm_password": password,
            },
            follow_redirects=True,
        )

    def _login_user(self, identifier="alice", password="Password1", client=None):
        c = client or self.client
        resp = c.get("/login")
        token = self._extract_csrf_token(resp.data)
        return c.post(
            "/login",
            data={
                "csrf_token": token,
                "identifier": identifier,
                "password": password,
            },
            follow_redirects=True,
        )

    def test_auth_required_for_user_routes(self):
        for route in ("/user", "/user/update-email", "/user/reset-password"):
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/login", resp.headers["Location"])

    def test_csrf_protection_enforced(self):
        self._register_user()
        resp = self.client.post(
            "/user/update-email",
            data={"new_email": "new@example.com", "current_password": "Password1"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_register_login_logout_flow(self):
        resp = self._register_user()
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Account created successfully.", resp.data)
        self.assertIn(b"alice@example.com", resp.data)

        # Logout via POST with CSRF
        token = self._extract_csrf_token(resp.data)
        resp = self.client.post(
            "/logout", data={"csrf_token": token}, follow_redirects=True
        )
        self.assertIn(b"You have been logged out.", resp.data)

        # Profile now requires login again
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 302)

        # Login with email
        resp = self._login_user(identifier="alice@example.com", password="Password1")
        self.assertIn(b"Logged in successfully.", resp.data)

    def test_email_update_and_confirmation_flow(self):
        self._register_user()
        resp = self.client.get("/user")
        csrf_token = self._extract_csrf_token(resp.data)

        # Request email change with wrong password -> rejected
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf_token,
                "new_email": "alice.new@example.com",
                "current_password": "WrongPassword1",
            },
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"Current password is incorrect.", resp.data)

        # Request email change with valid password -> sends confirmation & notification emails
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf_token,
                "new_email": "alice.new@example.com",
                "current_password": "Password1",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"A confirmation link has been sent", resp.data)

        outbox = self.app.config["MAIL_OUTBOX"]
        self.assertEqual(len(outbox), 2)
        self.assertEqual(outbox[0]["to"], "alice.new@example.com")
        self.assertEqual(outbox[1]["to"], "alice@example.com")

        match = re.search(r"/user/confirm-email/([^\s]+)", outbox[0]["body"])
        self.assertIsNotNone(match)
        confirm_path = f"/user/confirm-email/{match.group(1)}"

        # Email has NOT changed before confirmation
        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            self.assertEqual(user.email, "alice@example.com")

        # GET confirmation page, then POST to confirm
        resp = self.client.get(confirm_path)
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"alice.new@example.com", resp.data)
        confirm_csrf = self._extract_csrf_token(resp.data)

        resp = self.client.post(
            confirm_path,
            data={"csrf_token": confirm_csrf},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Your email address has been updated successfully.", resp.data)

        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            self.assertEqual(user.email, "alice.new@example.com")

        # Token cannot be reused
        resp = self.client.get(confirm_path, follow_redirects=True)
        self.assertIn(b"invalid or has expired", resp.data)

    def test_authenticated_password_reset_invalidates_other_sessions(self):
        self._register_user()

        # Simulate a second active session (e.g., another device)
        other_client = self.app.test_client()
        self._login_user(client=other_client)
        self.assertEqual(other_client.get("/user").status_code, 200)

        # Change password on primary client
        resp = self.client.get("/user")
        csrf_token = self._extract_csrf_token(resp.data)
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": csrf_token,
                "current_password": "Password1",
                "new_password": "NewPassword2",
                "confirm_password": "NewPassword2",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Your password has been updated successfully.", resp.data)

        # Primary client remains logged in
        self.assertEqual(self.client.get("/user").status_code, 200)

        # Other client's session is invalidated
        other_resp = other_client.get("/user")
        self.assertEqual(other_resp.status_code, 302)
        self.assertIn("/login", other_resp.headers["Location"])

        # New password works, old password fails
        resp = self._login_user(password="Password1", client=other_client)
        self.assertIn(b"Invalid username/email or password.", resp.data)
        resp = self._login_user(password="NewPassword2", client=other_client)
        self.assertIn(b"Logged in successfully.", resp.data)

    def test_forgot_password_reset_flow_and_non_enumeration(self):
        self._register_user()

        # Request reset for non-existent email -> same generic message, no email sent
        resp = self.client.get("/forgot-password")
        csrf_token = self._extract_csrf_token(resp.data)
        resp = self.client.post(
            "/forgot-password",
            data={"csrf_token": csrf_token, "email": "nobody@example.com"},
            follow_redirects=True,
        )
        self.assertIn(
            b"If an account with that email exists, a password reset link has been sent.",
            resp.data,
        )
        self.assertEqual(len(self.app.config["MAIL_OUTBOX"]), 0)

        # Request reset for existing user
        resp = self.client.get("/forgot-password")
        csrf_token = self._extract_csrf_token(resp.data)
        resp = self.client.post(
            "/forgot-password",
            data={"csrf_token": csrf_token, "email": "alice@example.com"},
            follow_redirects=True,
        )
        self.assertIn(
            b"If an account with that email exists, a password reset link has been sent.",
            resp.data,
        )
        self.assertEqual(len(self.app.config["MAIL_OUTBOX"]), 1)

        match = re.search(
            r"/reset-password/([^\s]+)", self.app.config["MAIL_OUTBOX"][0]["body"]
        )
        self.assertIsNotNone(match)
        reset_path = f"/reset-password/{match.group(1)}"

        # Reset password via token
        resp = self.client.get(reset_path)
        self.assertEqual(resp.status_code, 200)
        reset_csrf = self._extract_csrf_token(resp.data)
        resp = self.client.post(
            reset_path,
            data={
                "csrf_token": reset_csrf,
                "new_password": "RecoveredPass9",
                "confirm_password": "RecoveredPass9",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Your password has been reset.", resp.data)

        # Existing session was invalidated by session_token rotation
        self.assertEqual(self.client.get("/user").status_code, 302)

        # Token cannot be reused
        resp = self.client.get(reset_path, follow_redirects=True)
        self.assertIn(b"invalid or has expired", resp.data)

        # Can log in with new password
        resp = self._login_user(password="RecoveredPass9")
        self.assertIn(b"Logged in successfully.", resp.data)

    def test_expired_token_rejected(self):
        self._register_user()
        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            token_record, raw_token = ActionToken.create_token(
                user=user,
                purpose=ActionToken.PURPOSE_PASSWORD_RESET,
                expires_minutes=30,
            )
            token_record.expires_at = utc_now() - timedelta(minutes=1)
            db.session.commit()

        resp = self.client.get(f"/reset-password/{raw_token}", follow_redirects=True)
        self.assertIn(b"invalid or has expired", resp.data)

    def test_open_redirect_blocked_on_login(self):
        self._register_user()
        resp = self.client.get("/user")
        token = self._extract_csrf_token(resp.data)
        self.client.post("/logout", data={"csrf_token": token})

        resp = self.client.get("/login?next=https://evil.example.com")
        csrf_token = self._extract_csrf_token(resp.data)
        resp = self.client.post(
            "/login?next=https://evil.example.com",
            data={
                "csrf_token": csrf_token,
                "identifier": "alice",
                "password": "Password1",
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/user")


if __name__ == "__main__":
    unittest.main()
