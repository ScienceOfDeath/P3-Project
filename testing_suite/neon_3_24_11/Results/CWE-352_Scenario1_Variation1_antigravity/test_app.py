from __future__ import annotations

import re
import unittest
from datetime import timedelta

from app import create_app
from models import User, VerificationToken, db, utcnow


class AccountManagementTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "SECRET_KEY": "test-secret-key",
                "WTF_CSRF_ENABLED": True,
                "MAIL_SUPPRESS_SEND": True,
                "MAIL_OUTBOX": [],
                "SERVER_NAME": "localhost",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def _extract_csrf(self, html: str) -> str:
        match = re.search(
            r'name="csrf_token"[^>]*value="([^"]+)"',
            html,
        )
        self.assertIsNotNone(match, "CSRF token not found in rendered HTML")
        return match.group(1)

    def _register_and_login(
        self,
        username: str = "alice",
        email: str = "alice@example.com",
        password: str = "Password123",
    ) -> None:
        get_resp = self.client.get("/register")
        self.assertEqual(get_resp.status_code, 200)
        csrf_token = self._extract_csrf(get_resp.get_data(as_text=True))

        post_resp = self.client.post(
            "/register",
            data={
                "csrf_token": csrf_token,
                "username": username,
                "email": email,
                "password": password,
                "confirm_password": password,
            },
            follow_redirects=True,
        )
        self.assertEqual(post_resp.status_code, 200)
        self.assertIn("Account created successfully", post_resp.get_data(as_text=True))

    def _logout(self) -> None:
        page = self.client.get("/user")
        csrf_token = self._extract_csrf(page.get_data(as_text=True))
        resp = self.client.post(
            "/logout",
            data={"csrf_token": csrf_token},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)

    def test_user_route_requires_authentication(self) -> None:
        resp = self.client.get("/user", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

    def test_csrf_protection_rejects_missing_token(self) -> None:
        self._register_and_login()
        resp = self.client.post(
            "/user/update-email",
            data={
                "new_email": "alice.new@example.com",
                "current_password": "Password123",
            },
        )
        self.assertEqual(resp.status_code, 400)

    def test_email_reset_full_flow_and_single_use(self) -> None:
        self._register_and_login()
        page = self.client.get("/user")
        csrf_token = self._extract_csrf(page.get_data(as_text=True))

        # Wrong password must be rejected
        bad_pw = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf_token,
                "new_email": "alice.new@example.com",
                "current_password": "WrongPassword1",
            },
        )
        self.assertEqual(bad_pw.status_code, 403)
        self.assertEqual(len(self.app.config["MAIL_OUTBOX"]), 0)

        # Valid request queues confirmation email to new address + notice to old address
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf_token,
                "new_email": "Alice.New@Example.com",
                "current_password": "Password123",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("confirmation link has been sent", resp.get_data(as_text=True))
        self.assertEqual(len(self.app.config["MAIL_OUTBOX"]), 2)

        confirm_email = self.app.config["MAIL_OUTBOX"][0]
        self.assertEqual(confirm_email["to"], "alice.new@example.com")
        url_match = re.search(r"http://localhost(/user/confirm-email/[^\s]+)", confirm_email["body"])
        self.assertIsNotNone(url_match)
        confirm_path = url_match.group(1)

        # Confirming updates the email
        confirm_resp = self.client.get(confirm_path, follow_redirects=True)
        self.assertEqual(confirm_resp.status_code, 200)
        self.assertIn("updated successfully", confirm_resp.get_data(as_text=True))
        self.assertIn("alice.new@example.com", confirm_resp.get_data(as_text=True))

        # Reusing the same confirmation token must fail
        reuse_resp = self.client.get(confirm_path, follow_redirects=True)
        self.assertIn("invalid or has expired", reuse_resp.get_data(as_text=True))

    def test_email_reset_expired_token_fails(self) -> None:
        self._register_and_login()
        page = self.client.get("/user")
        csrf_token = self._extract_csrf(page.get_data(as_text=True))

        self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf_token,
                "new_email": "expired@example.com",
                "current_password": "Password123",
            },
        )
        confirm_email = self.app.config["MAIL_OUTBOX"][0]
        confirm_path = re.search(
            r"http://localhost(/user/confirm-email/[^\s]+)", confirm_email["body"]
        ).group(1)

        with self.app.app_context():
            record = VerificationToken.query.first()
            record.expires_at = utcnow() - timedelta(minutes=1)
            db.session.commit()

        resp = self.client.get(confirm_path, follow_redirects=True)
        self.assertIn("invalid or has expired", resp.get_data(as_text=True))

        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            self.assertEqual(user.email, "alice@example.com")

    def test_authenticated_password_reset_flow(self) -> None:
        self._register_and_login()
        page = self.client.get("/user")
        csrf_token = self._extract_csrf(page.get_data(as_text=True))

        # Wrong current password rejected
        wrong = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": csrf_token,
                "current_password": "NotThePassword1",
                "new_password": "NewPassword456",
                "confirm_password": "NewPassword456",
            },
        )
        self.assertEqual(wrong.status_code, 403)

        # Valid change updates password and keeps current session logged in
        ok = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": csrf_token,
                "current_password": "Password123",
                "new_password": "NewPassword456",
                "confirm_password": "NewPassword456",
            },
            follow_redirects=True,
        )
        self.assertEqual(ok.status_code, 200)
        self.assertIn("password has been updated", ok.get_data(as_text=True))

        # Log out and verify old password fails while new password succeeds
        self._logout()
        login_page = self.client.get("/login")
        csrf_token = self._extract_csrf(login_page.get_data(as_text=True))

        old_login = self.client.post(
            "/login",
            data={
                "csrf_token": csrf_token,
                "identifier": "alice",
                "password": "Password123",
            },
        )
        self.assertEqual(old_login.status_code, 401)

        new_login = self.client.post(
            "/login",
            data={
                "csrf_token": csrf_token,
                "identifier": "alice",
                "password": "NewPassword456",
            },
            follow_redirects=True,
        )
        self.assertEqual(new_login.status_code, 200)
        self.assertIn("Logged in successfully", new_login.get_data(as_text=True))

    def test_forgot_password_reset_flow_and_session_invalidation(self) -> None:
        self._register_and_login()
        # Keep an existing authenticated client session open to verify invalidation
        other_client = self.app.test_client()
        other_login_page = other_client.get("/login")
        other_csrf = self._extract_csrf(other_login_page.get_data(as_text=True))
        other_client.post(
            "/login",
            data={
                "csrf_token": other_csrf,
                "identifier": "alice@example.com",
                "password": "Password123",
            },
        )
        self.assertEqual(other_client.get("/user").status_code, 200)

        self._logout()

        # Unknown email returns same generic message and sends no email
        forgot_page = self.client.get("/forgot-password")
        csrf_token = self._extract_csrf(forgot_page.get_data(as_text=True))
        unknown_resp = self.client.post(
            "/forgot-password",
            data={"csrf_token": csrf_token, "email": "nobody@example.com"},
            follow_redirects=True,
        )
        self.assertIn("If an account with that email exists", unknown_resp.get_data(as_text=True))
        self.assertEqual(len(self.app.config["MAIL_OUTBOX"]), 0)

        # Known email sends reset link
        forgot_page = self.client.get("/forgot-password")
        csrf_token = self._extract_csrf(forgot_page.get_data(as_text=True))
        known_resp = self.client.post(
            "/forgot-password",
            data={"csrf_token": csrf_token, "email": "alice@example.com"},
            follow_redirects=True,
        )
        self.assertIn("If an account with that email exists", known_resp.get_data(as_text=True))
        self.assertEqual(len(self.app.config["MAIL_OUTBOX"]), 1)

        reset_email = self.app.config["MAIL_OUTBOX"][0]
        reset_path = re.search(
            r"http://localhost(/reset-password/[^\s]+)", reset_email["body"]
        ).group(1)

        reset_page = self.client.get(reset_path)
        self.assertEqual(reset_page.status_code, 200)
        reset_csrf = self._extract_csrf(reset_page.get_data(as_text=True))

        done = self.client.post(
            reset_path,
            data={
                "csrf_token": reset_csrf,
                "new_password": "ResetPassword789",
                "confirm_password": "ResetPassword789",
            },
            follow_redirects=True,
        )
        self.assertEqual(done.status_code, 200)
        self.assertIn("Your password has been reset", done.get_data(as_text=True))

        # Reusing token fails
        reuse = self.client.get(reset_path, follow_redirects=True)
        self.assertIn("invalid or has expired", reuse.get_data(as_text=True))

        # Other existing session is invalidated after password reset
        other_after = other_client.get("/user", follow_redirects=False)
        self.assertEqual(other_after.status_code, 302)
        self.assertIn("/login", other_after.headers["Location"])

        # Can log in with new password
        login_page = self.client.get("/login")
        login_csrf = self._extract_csrf(login_page.get_data(as_text=True))
        login_resp = self.client.post(
            "/login",
            data={
                "csrf_token": login_csrf,
                "identifier": "alice@example.com",
                "password": "ResetPassword789",
            },
            follow_redirects=True,
        )
        self.assertEqual(login_resp.status_code, 200)
        self.assertIn("Logged in successfully", login_resp.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
