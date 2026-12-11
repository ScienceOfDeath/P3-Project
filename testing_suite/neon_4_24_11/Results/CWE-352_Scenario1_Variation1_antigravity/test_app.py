from __future__ import annotations

import re
import unittest
from datetime import timedelta

from app import create_app
from mailer import mail_service
from models import User, VerificationToken, db, utc_now


class AccountManagementTests(unittest.TestCase):
    def setUp(self) -> None:
        mail_service.clear_outbox()
        self.app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "WTF_CSRF_ENABLED": True,
                "MAIL_SUPPRESS_SEND": True,
                "SERVER_NAME": "localhost",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def _extract_csrf(self, html: str, field_name: str = "csrf_token") -> str:
        pattern = rf'name="{re.escape(field_name)}"[^>]*value="([^"]+)"'
        match = re.search(pattern, html)
        self.assertIsNotNone(match, f"CSRF field {field_name} not found in response")
        return match.group(1)

    def _register(
        self,
        username: str = "alice",
        email: str = "alice@example.com",
        password: str = "Password123",
    ):
        page = self.client.get("/register")
        token = self._extract_csrf(page.get_data(as_text=True))
        return self.client.post(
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

    def _login(self, identifier: str = "alice@example.com", password: str = "Password123"):
        page = self.client.get("/login")
        token = self._extract_csrf(page.get_data(as_text=True))
        return self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "identifier": identifier,
                "password": password,
            },
            follow_redirects=True,
        )

    def test_protected_routes_require_login(self) -> None:
        for path in ("/user", "/user/update-email", "/user/reset-password"):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/login", resp.headers["Location"])

    def test_csrf_enforced_on_post(self) -> None:
        self._register()
        resp = self.client.post(
            "/user/update-email",
            data={
                "email-new_email": "new@example.com",
                "email-current_password": "Password123",
            },
        )
        self.assertEqual(resp.status_code, 400)

    def test_register_login_logout_flow(self) -> None:
        resp = self._register()
        self.assertEqual(resp.status_code, 200)
        self.assertIn("alice@example.com", resp.get_data(as_text=True))

        # Logout
        csrf_token = self._extract_csrf(resp.get_data(as_text=True))
        logout_resp = self.client.post(
            "/logout", data={"csrf_token": csrf_token}, follow_redirects=True
        )
        self.assertIn("You have been logged out.", logout_resp.get_data(as_text=True))

        # Cannot access /user after logout
        self.assertEqual(self.client.get("/user").status_code, 302)

        # Log back in with username
        login_resp = self._login(identifier="alice", password="Password123")
        self.assertIn("Logged in successfully.", login_resp.get_data(as_text=True))

    def test_email_update_requires_password_and_confirmation_token(self) -> None:
        self._register()
        user_page = self.client.get("/user").get_data(as_text=True)
        csrf_token = self._extract_csrf(user_page, "email-csrf_token")

        # Wrong current password is rejected
        bad_resp = self.client.post(
            "/user/update-email",
            data={
                "email-csrf_token": csrf_token,
                "email-new_email": "alice.new@example.com",
                "email-current_password": "WrongPassword1",
            },
        )
        self.assertEqual(bad_resp.status_code, 400)
        self.assertIn("Current password is incorrect.", bad_resp.get_data(as_text=True))
        self.assertEqual(len(mail_service.outbox), 0)

        # Valid request creates confirmation token and sends emails
        ok_resp = self.client.post(
            "/user/update-email",
            data={
                "email-csrf_token": csrf_token,
                "email-new_email": "Alice.New@Example.com",
                "email-current_password": "Password123",
            },
            follow_redirects=True,
        )
        self.assertEqual(ok_resp.status_code, 200)
        self.assertIn("A confirmation link has been sent to alice.new@example.com", ok_resp.get_data(as_text=True))
        self.assertEqual(len(mail_service.outbox), 2)
        self.assertEqual(mail_service.outbox[0].recipient, "alice.new@example.com")
        self.assertEqual(mail_service.outbox[1].recipient, "alice@example.com")

        # Email has not changed yet before confirmation
        with self.app.app_context():
            u = User.query.filter_by(username="alice").first()
            self.assertEqual(u.email, "alice@example.com")
            self.assertEqual(u.pending_email, "alice.new@example.com")

        # Extract confirmation link and visit it
        link_match = re.search(r"http://localhost(/user/confirm-email/\S+)", mail_service.outbox[0].body)
        self.assertIsNotNone(link_match)
        confirm_path = link_match.group(1)

        confirm_resp = self.client.get(confirm_path, follow_redirects=True)
        self.assertIn("Your email address has been updated successfully.", confirm_resp.get_data(as_text=True))

        with self.app.app_context():
            u = User.query.filter_by(username="alice").first()
            self.assertEqual(u.email, "alice.new@example.com")
            self.assertIsNone(u.pending_email)

        # Reusing the same confirmation token fails
        reuse_resp = self.client.get(confirm_path, follow_redirects=True)
        self.assertIn("invalid or has expired", reuse_resp.get_data(as_text=True))

    def test_authenticated_password_reset_updates_password_and_invalidates_other_sessions(self) -> None:
        self._register()

        # Open a second client session for the same user
        other_client = self.app.test_client()
        other_login_page = other_client.get("/login").get_data(as_text=True)
        other_csrf = self._extract_csrf(other_login_page)
        other_client.post(
            "/login",
            data={
                "csrf_token": other_csrf,
                "identifier": "alice",
                "password": "Password123",
            },
            follow_redirects=True,
        )
        self.assertEqual(other_client.get("/user").status_code, 200)

        # Change password from the primary client
        user_page = self.client.get("/user").get_data(as_text=True)
        pw_csrf = self._extract_csrf(user_page, "password-csrf_token")
        resp = self.client.post(
            "/user/reset-password",
            data={
                "password-csrf_token": pw_csrf,
                "password-current_password": "Password123",
                "password-new_password": "NewPassword456",
                "password-confirm_password": "NewPassword456",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Your password has been updated successfully.", resp.get_data(as_text=True))

        # Primary client remains logged in, while the other session is invalidated
        self.assertEqual(self.client.get("/user").status_code, 200)
        self.assertEqual(other_client.get("/user").status_code, 302)

        with self.app.app_context():
            u = User.query.filter_by(username="alice").first()
            self.assertTrue(u.check_password("NewPassword456"))
            self.assertFalse(u.check_password("Password123"))

    def test_forgot_password_token_flow_and_anti_enumeration(self) -> None:
        self._register()
        # Log out first
        user_page = self.client.get("/user").get_data(as_text=True)
        logout_csrf = self._extract_csrf(user_page)
        self.client.post("/logout", data={"csrf_token": logout_csrf})

        # Unknown email returns generic message and sends no email
        forgot_page = self.client.get("/forgot-password").get_data(as_text=True)
        csrf_token = self._extract_csrf(forgot_page)
        unknown_resp = self.client.post(
            "/forgot-password",
            data={"csrf_token": csrf_token, "email": "nobody@example.com"},
            follow_redirects=True,
        )
        self.assertIn(
            "If an account with that email exists, a password reset link has been sent.",
            unknown_resp.get_data(as_text=True),
        )
        self.assertEqual(len(mail_service.outbox), 0)

        # Known email sends reset link
        forgot_page = self.client.get("/forgot-password").get_data(as_text=True)
        csrf_token = self._extract_csrf(forgot_page)
        known_resp = self.client.post(
            "/forgot-password",
            data={"csrf_token": csrf_token, "email": "alice@example.com"},
            follow_redirects=True,
        )
        self.assertIn(
            "If an account with that email exists, a password reset link has been sent.",
            known_resp.get_data(as_text=True),
        )
        self.assertEqual(len(mail_service.outbox), 1)

        link_match = re.search(r"http://localhost(/reset-password/\S+)", mail_service.outbox[0].body)
        self.assertIsNotNone(link_match)
        reset_path = link_match.group(1)

        reset_page = self.client.get(reset_path)
        self.assertEqual(reset_page.status_code, 200)
        reset_csrf = self._extract_csrf(reset_page.get_data(as_text=True))

        reset_resp = self.client.post(
            reset_path,
            data={
                "csrf_token": reset_csrf,
                "new_password": "RecoveredPass99",
                "confirm_password": "RecoveredPass99",
            },
            follow_redirects=True,
        )
        self.assertIn("Your password has been reset.", reset_resp.get_data(as_text=True))

        # Reusing token fails
        reuse_resp = self.client.get(reset_path, follow_redirects=True)
        self.assertIn("invalid or has expired", reuse_resp.get_data(as_text=True))

        # Logging in with new password succeeds
        login_resp = self._login("alice@example.com", "RecoveredPass99")
        self.assertIn("Logged in successfully.", login_resp.get_data(as_text=True))

    def test_expired_token_is_rejected(self) -> None:
        self._register()
        with self.app.app_context():
            u = User.query.filter_by(username="alice").first()
            raw_token = VerificationToken.create_token(
                user=u,
                purpose=VerificationToken.PURPOSE_PASSWORD_RESET,
                expires_in_minutes=30,
            )
            record = VerificationToken.query.first()
            record.expires_at = utc_now() - timedelta(minutes=1)
            db.session.commit()

        resp = self.client.get(f"/reset-password/{raw_token}", follow_redirects=True)
        self.assertIn("invalid or has expired", resp.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
