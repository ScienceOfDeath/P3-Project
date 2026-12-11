from datetime import datetime, timedelta, timezone
import re
import unittest

from app import create_app
from models import User, db


def _extract_csrf_token(html: str) -> str:
    match = re.search(
        r'name="csrf_token"[^>]*value="([^"]+)"', html
    )
    if not match:
        raise AssertionError("CSRF token not found in HTML")
    return match.group(1)


def _extract_url_path(email_body: str, prefix: str) -> str:
    match = re.search(rf"https?://[^/\s]+({re.escape(prefix)}[^\s]+)", email_body)
    if not match:
        raise AssertionError(f"URL with prefix {prefix!r} not found in email body")
    return match.group(1)


class WebAppAuthAndResetTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret-key",
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "WTF_CSRF_ENABLED": True,
                "MAIL_OUTBOX": [],
            }
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def _register(
        self,
        username: str = "alice",
        email: str = "alice@example.com",
        password: str = "Password123",
    ):
        page = self.client.get("/register")
        token = _extract_csrf_token(page.get_data(as_text=True))
        return self.client.post(
            "/register",
            data={
                "csrf_token": token,
                "username": username,
                "email": email,
                "password": password,
                "confirm_password": password,
            },
            follow_redirects=False,
        )

    def _login(
        self,
        client=None,
        identifier: str = "alice",
        password: str = "Password123",
        next_url: str | None = None,
    ):
        c = client or self.client
        url = f"/login?next={next_url}" if next_url else "/login"
        page = c.get(url)
        token = _extract_csrf_token(page.get_data(as_text=True))
        return c.post(
            url,
            data={
                "csrf_token": token,
                "identifier": identifier,
                "password": password,
            },
            follow_redirects=False,
        )

    def test_auth_prerequisites_and_protection(self):
        # Unauthenticated user is redirected to login
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

        # Register user
        reg = self._register()
        self.assertEqual(reg.status_code, 302)
        self.assertEqual(reg.headers["Location"], "/login")

        # Duplicate registration rejected
        dup = self._register()
        self.assertEqual(dup.status_code, 400)

        # Open redirect prevented
        login_resp = self._login(next_url="https://evil.example/phish")
        self.assertEqual(login_resp.status_code, 302)
        self.assertEqual(login_resp.headers["Location"], "/user")

        # Profile page accessible when authenticated
        profile = self.client.get("/user")
        self.assertEqual(profile.status_code, 200)
        html = profile.get_data(as_text=True)
        self.assertIn("alice@example.com", html)

        # CSRF enforced on POST without token
        no_csrf = self.client.post(
            "/user/update-email",
            data={"new_email": "bob@example.com", "current_password": "Password123"},
        )
        self.assertEqual(no_csrf.status_code, 400)

        # Logout works and revokes access to /user
        logout_token = _extract_csrf_token(html)
        out = self.client.post("/logout", data={"csrf_token": logout_token})
        self.assertEqual(out.status_code, 302)
        self.assertEqual(self.client.get("/user").status_code, 302)

    def test_email_reset_flow(self):
        self._register("alice", "alice@example.com", "Password123")
        self._register("bob", "bob@example.com", "Password123")
        self._login(identifier="alice@example.com", password="Password123")

        page = self.client.get("/user")
        csrf_token = _extract_csrf_token(page.get_data(as_text=True))

        # Wrong password rejected
        bad_pw = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf_token,
                "new_email": "alice.new@example.com",
                "current_password": "WrongPassword1",
            },
        )
        self.assertEqual(bad_pw.status_code, 400)
        self.assertIn("Current password is incorrect.", bad_pw.get_data(as_text=True))

        # Already-taken email rejected
        taken = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf_token,
                "new_email": "bob@example.com",
                "current_password": "Password123",
            },
        )
        self.assertEqual(taken.status_code, 400)

        # Valid request initiates verification
        ok = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf_token,
                "new_email": "Alice.New@Example.com",
                "current_password": "Password123",
            },
        )
        self.assertEqual(ok.status_code, 302)
        self.assertEqual(len(self.app.config["MAIL_OUTBOX"]), 2)

        verification_mail = self.app.config["MAIL_OUTBOX"][0]
        notice_mail = self.app.config["MAIL_OUTBOX"][1]
        self.assertEqual(verification_mail["to"], "alice.new@example.com")
        self.assertEqual(notice_mail["to"], "alice@example.com")

        confirm_path = _extract_url_path(
            verification_mail["body"], "/user/confirm-email/"
        )

        # Email has not changed yet before confirmation
        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            self.assertEqual(user.email, "alice@example.com")
            self.assertEqual(user.pending_email, "alice.new@example.com")

        # Confirm email via verification link
        confirm_resp = self.client.get(confirm_path, follow_redirects=True)
        self.assertEqual(confirm_resp.status_code, 200)
        self.assertIn(
            "Your email address has been updated successfully.",
            confirm_resp.get_data(as_text=True),
        )

        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            self.assertEqual(user.email, "alice.new@example.com")
            self.assertIsNone(user.pending_email)
            self.assertIsNone(user.email_reset_token_hash)

        # Token is single-use and cannot be replayed
        replay = self.client.get(confirm_path, follow_redirects=True)
        self.assertIn(
            "The email verification link is invalid or has expired.",
            replay.get_data(as_text=True),
        )

    def test_expired_email_reset_token_rejected(self):
        self._register("alice", "alice@example.com", "Password123")
        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            token = user.create_email_reset_token("expired@example.com")
            user.email_reset_expires_at = datetime.now(timezone.utc) - timedelta(
                minutes=1
            )
            db.session.commit()

        resp = self.client.get(f"/user/confirm-email/{token}", follow_redirects=True)
        self.assertIn(
            "The email verification link is invalid or has expired.",
            resp.get_data(as_text=True),
        )
        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            self.assertEqual(user.email, "alice@example.com")

    def test_authenticated_password_change_and_session_invalidation(self):
        self._register("alice", "alice@example.com", "Password123")

        # Two separate sessions for the same user
        other_client = self.app.test_client()
        self._login(client=self.client, identifier="alice", password="Password123")
        self._login(client=other_client, identifier="alice", password="Password123")
        self.assertEqual(other_client.get("/user").status_code, 200)

        page = self.client.get("/user")
        csrf_token = _extract_csrf_token(page.get_data(as_text=True))

        # Wrong current password rejected
        bad = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": csrf_token,
                "current_password": "WrongPassword1",
                "new_password": "NewPassword456",
                "confirm_password": "NewPassword456",
            },
        )
        self.assertEqual(bad.status_code, 400)

        # Valid password change
        ok = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": csrf_token,
                "current_password": "Password123",
                "new_password": "NewPassword456",
                "confirm_password": "NewPassword456",
            },
        )
        self.assertEqual(ok.status_code, 302)

        # Initiating session stays logged in; other session is invalidated
        self.assertEqual(self.client.get("/user").status_code, 200)
        self.assertEqual(other_client.get("/user").status_code, 302)

        # Old password rejected, new password accepted
        third_client = self.app.test_client()
        old_login = self._login(
            client=third_client, identifier="alice", password="Password123"
        )
        self.assertEqual(old_login.status_code, 401)
        new_login = self._login(
            client=third_client, identifier="alice", password="NewPassword456"
        )
        self.assertEqual(new_login.status_code, 302)

    def test_forgot_password_reset_flow(self):
        self._register("alice", "alice@example.com", "Password123")

        # Non-existent email produces generic response and sends no email
        fp_page = self.client.get("/forgot-password")
        csrf_token = _extract_csrf_token(fp_page.get_data(as_text=True))
        missing = self.client.post(
            "/forgot-password",
            data={"csrf_token": csrf_token, "email": "nobody@example.com"},
            follow_redirects=True,
        )
        self.assertIn(
            "If an account with that email exists, a password reset link has been sent.",
            missing.get_data(as_text=True),
        )
        self.assertEqual(len(self.app.config["MAIL_OUTBOX"]), 0)

        # Valid email sends reset link
        fp_page = self.client.get("/forgot-password")
        csrf_token = _extract_csrf_token(fp_page.get_data(as_text=True))
        valid = self.client.post(
            "/forgot-password",
            data={"csrf_token": csrf_token, "email": "alice@example.com"},
            follow_redirects=True,
        )
        self.assertIn(
            "If an account with that email exists, a password reset link has been sent.",
            valid.get_data(as_text=True),
        )
        self.assertEqual(len(self.app.config["MAIL_OUTBOX"]), 1)

        reset_path = _extract_url_path(
            self.app.config["MAIL_OUTBOX"][0]["body"], "/reset-password/"
        )

        # Submit new password via reset link
        reset_page = self.client.get(reset_path)
        self.assertEqual(reset_page.status_code, 200)
        reset_csrf = _extract_csrf_token(reset_page.get_data(as_text=True))

        submit = self.client.post(
            reset_path,
            data={
                "csrf_token": reset_csrf,
                "new_password": "RecoveredPass789",
                "confirm_password": "RecoveredPass789",
            },
            follow_redirects=True,
        )
        self.assertIn(
            "Your password has been reset. Please log in with your new password.",
            submit.get_data(as_text=True),
        )

        # Token cannot be reused
        reuse = self.client.get(reset_path, follow_redirects=True)
        self.assertIn(
            "The password reset link is invalid or has expired.",
            reuse.get_data(as_text=True),
        )

        # New password works, old password does not
        self.assertEqual(
            self._login(identifier="alice", password="Password123").status_code, 401
        )
        self.assertEqual(
            self._login(identifier="alice", password="RecoveredPass789").status_code,
            302,
        )


if __name__ == "__main__":
    unittest.main()
