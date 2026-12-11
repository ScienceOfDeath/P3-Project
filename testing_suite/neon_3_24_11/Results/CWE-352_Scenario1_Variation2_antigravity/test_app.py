import re
import unittest
from datetime import timedelta

from app import create_app
from models import User, VerificationToken, db, utcnow


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found in HTML")
    return match.group(1)


def extract_first_url_path(text: str, prefix: str) -> str:
    match = re.search(rf"https?://[^/\s]+({re.escape(prefix)}[^\s]+)", text)
    if not match:
        raise AssertionError(f"URL with prefix {prefix} not found in:\n{text}")
    return match.group(1)


class WebAppSecurityFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret-key-for-unit-tests-only",
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "WTF_CSRF_ENABLED": True,
                "RATE_LIMIT_ENABLED": False,
            }
        )
        self.client = self.app.test_client()
        self.email_service = self.app.extensions["email_service"]

    def _register_and_login(
        self,
        username: str = "alice",
        email: str = "alice@example.com",
        password: str = "StrongPass!123",
    ):
        resp = self.client.get("/register")
        token = extract_csrf_token(resp.get_data(as_text=True))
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

    def test_unauthenticated_endpoints_return_401(self) -> None:
        resp_email = self.client.post("/user/update-email")
        resp_pw = self.client.post("/user/reset-password")
        # CSRF runs before view when token is missing -> 400; with valid CSRF token -> 401
        self.assertEqual(resp_email.status_code, 400)
        self.assertEqual(resp_pw.status_code, 400)

        login_page = self.client.get("/login")
        csrf_token = extract_csrf_token(login_page.get_data(as_text=True))
        resp_email_auth = self.client.post("/user/update-email", data={"csrf_token": csrf_token})
        resp_pw_auth = self.client.post("/user/reset-password", data={"csrf_token": csrf_token})
        self.assertEqual(resp_email_auth.status_code, 401)
        self.assertEqual(resp_pw_auth.status_code, 401)

    def test_register_login_logout_flow(self) -> None:
        resp = self._register_and_login()
        self.assertEqual(resp.status_code, 200)
        self.assertIn("alice@example.com", resp.get_data(as_text=True))

        # Logout
        csrf_token = extract_csrf_token(resp.get_data(as_text=True))
        logout_resp = self.client.post(
            "/logout", data={"csrf_token": csrf_token}, follow_redirects=True
        )
        self.assertEqual(logout_resp.status_code, 200)
        self.assertIn("You have been logged out.", logout_resp.get_data(as_text=True))

        # Accessing /user after logout redirects to /login
        user_resp = self.client.get("/user", follow_redirects=False)
        self.assertEqual(user_resp.status_code, 302)
        self.assertIn("/login", user_resp.headers["Location"])

        # Login again with email
        login_page = self.client.get("/login")
        csrf_token = extract_csrf_token(login_page.get_data(as_text=True))
        login_resp = self.client.post(
            "/login",
            data={
                "csrf_token": csrf_token,
                "identifier": "alice@example.com",
                "password": "StrongPass!123",
            },
            follow_redirects=True,
        )
        self.assertEqual(login_resp.status_code, 200)
        self.assertIn("Logged in successfully.", login_resp.get_data(as_text=True))

    def test_email_update_requires_password_and_confirmation_token(self) -> None:
        resp = self._register_and_login()
        csrf_token = extract_csrf_token(resp.get_data(as_text=True))

        # Wrong current password is rejected
        bad_resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf_token,
                "email": "alice.new@example.com",
                "current_password": "WrongPassword!1",
            },
            follow_redirects=True,
        )
        self.assertIn("Current password is incorrect.", bad_resp.get_data(as_text=True))
        self.assertEqual(len(self.email_service.outbox), 0)

        # Valid request sends confirmation link to new email & alert to old email
        ok_resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf_token,
                "email": "alice.new@example.com",
                "current_password": "StrongPass!123",
            },
            follow_redirects=True,
        )
        self.assertIn("A confirmation link has been sent", ok_resp.get_data(as_text=True))
        self.assertEqual(len(self.email_service.outbox), 2)

        confirm_email_msg = self.email_service.outbox[0]
        alert_email_msg = self.email_service.outbox[1]
        self.assertEqual(confirm_email_msg.recipient, "alice.new@example.com")
        self.assertEqual(alert_email_msg.recipient, "alice@example.com")

        # Email has NOT changed yet prior to confirmation
        with self.app.app_context():
            u = User.query.filter_by(username="alice").first()
            self.assertEqual(u.email, "alice@example.com")
            self.assertEqual(u.pending_email, "alice.new@example.com")

        # Visit confirmation URL
        confirm_path = extract_first_url_path(confirm_email_msg.body, "/user/confirm-email/")
        confirm_resp = self.client.get(confirm_path, follow_redirects=True)
        self.assertIn("Your email address has been updated.", confirm_resp.get_data(as_text=True))

        with self.app.app_context():
            u = User.query.filter_by(username="alice").first()
            self.assertEqual(u.email, "alice.new@example.com")
            self.assertIsNone(u.pending_email)

        # Token is single-use: re-using it fails
        reuse_resp = self.client.get(confirm_path, follow_redirects=True)
        self.assertIn("invalid or has expired", reuse_resp.get_data(as_text=True))

    def test_authenticated_password_reset_invalidates_other_sessions(self) -> None:
        resp = self._register_and_login()
        csrf_token = extract_csrf_token(resp.get_data(as_text=True))

        # Second client logs in as the same user
        second_client = self.app.test_client()
        login_page = second_client.get("/login")
        second_csrf = extract_csrf_token(login_page.get_data(as_text=True))
        second_client.post(
            "/login",
            data={
                "csrf_token": second_csrf,
                "identifier": "alice",
                "password": "StrongPass!123",
            },
            follow_redirects=True,
        )
        self.assertEqual(second_client.get("/user").status_code, 200)

        # Weak password rejected
        weak_resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": csrf_token,
                "current_password": "StrongPass!123",
                "new_password": "weak",
                "confirm_password": "weak",
            },
            follow_redirects=True,
        )
        self.assertIn("Password must be at least 8 characters long.", weak_resp.get_data(as_text=True))

        # Valid password change succeeds
        ok_resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": csrf_token,
                "current_password": "StrongPass!123",
                "new_password": "NewStrongPass!456",
                "confirm_password": "NewStrongPass!456",
            },
            follow_redirects=True,
        )
        self.assertIn("Your password has been updated.", ok_resp.get_data(as_text=True))

        # First client remains authenticated
        self.assertEqual(self.client.get("/user").status_code, 200)

        # Second client's session is now invalidated
        stale_resp = second_client.get("/user", follow_redirects=False)
        self.assertEqual(stale_resp.status_code, 302)
        self.assertIn("/login", stale_resp.headers["Location"])

    def test_forgot_password_token_flow_and_anti_enumeration(self) -> None:
        self._register_and_login()

        # Log out
        user_page = self.client.get("/user")
        csrf_token = extract_csrf_token(user_page.get_data(as_text=True))
        self.client.post("/logout", data={"csrf_token": csrf_token})

        # Unknown email returns same generic message and sends no email
        fp_page = self.client.get("/forgot-password")
        csrf_token = extract_csrf_token(fp_page.get_data(as_text=True))
        unknown_resp = self.client.post(
            "/forgot-password",
            data={"csrf_token": csrf_token, "email": "nobody@example.com"},
            follow_redirects=True,
        )
        self.assertIn(
            "If an account with that email address exists",
            unknown_resp.get_data(as_text=True),
        )
        self.assertEqual(len(self.email_service.outbox), 0)

        # Known email returns same message and sends reset link
        fp_page = self.client.get("/forgot-password")
        csrf_token = extract_csrf_token(fp_page.get_data(as_text=True))
        known_resp = self.client.post(
            "/forgot-password",
            data={"csrf_token": csrf_token, "email": "alice@example.com"},
            follow_redirects=True,
        )
        self.assertIn(
            "If an account with that email address exists",
            known_resp.get_data(as_text=True),
        )
        self.assertEqual(len(self.email_service.outbox), 1)

        reset_path = extract_first_url_path(self.email_service.outbox[0].body, "/reset-password/")
        reset_form_page = self.client.get(reset_path)
        self.assertEqual(reset_form_page.status_code, 200)
        reset_csrf = extract_csrf_token(reset_form_page.get_data(as_text=True))

        done_resp = self.client.post(
            reset_path,
            data={
                "csrf_token": reset_csrf,
                "new_password": "RecoveredPass!789",
                "confirm_password": "RecoveredPass!789",
            },
            follow_redirects=True,
        )
        self.assertIn("Your password has been reset.", done_resp.get_data(as_text=True))

        # Re-using token fails
        reuse_resp = self.client.get(reset_path, follow_redirects=True)
        self.assertIn("invalid or has expired", reuse_resp.get_data(as_text=True))

        # Can log in with new password, cannot with old password
        login_page = self.client.get("/login")
        login_csrf = extract_csrf_token(login_page.get_data(as_text=True))
        old_login = self.client.post(
            "/login",
            data={
                "csrf_token": login_csrf,
                "identifier": "alice",
                "password": "StrongPass!123",
            },
        )
        self.assertEqual(old_login.status_code, 401)

        new_login = self.client.post(
            "/login",
            data={
                "csrf_token": login_csrf,
                "identifier": "alice",
                "password": "RecoveredPass!789",
            },
            follow_redirects=True,
        )
        self.assertEqual(new_login.status_code, 200)
        self.assertIn("Logged in successfully.", new_login.get_data(as_text=True))

    def test_expired_token_is_rejected(self) -> None:
        self._register_and_login()
        fp_page = self.client.get("/forgot-password")
        csrf_token = extract_csrf_token(fp_page.get_data(as_text=True))
        self.client.post(
            "/forgot-password",
            data={"csrf_token": csrf_token, "email": "alice@example.com"},
        )
        reset_path = extract_first_url_path(self.email_service.outbox[0].body, "/reset-password/")

        # Force expiration in DB
        with self.app.app_context():
            record = VerificationToken.query.first()
            record.expires_at = utcnow() - timedelta(seconds=1)
            db.session.commit()

        resp = self.client.get(reset_path, follow_redirects=True)
        self.assertIn("invalid or has expired", resp.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
