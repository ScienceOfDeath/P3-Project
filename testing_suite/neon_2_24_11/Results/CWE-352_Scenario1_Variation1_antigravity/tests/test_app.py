import re
import unittest
from datetime import timedelta

from app import create_app, rate_limiter
from config import TestingConfig
from mailer import mailer
from models import ActionToken, User, db, utcnow


class AuthAndResetTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(TestingConfig)
        self.client = self.app.test_client()
        mailer.clear_outbox()
        rate_limiter.reset()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def _get_csrf(self, path: str, client=None) -> str:
        c = client or self.client
        resp = c.get(path)
        self.assertEqual(resp.status_code, 200)
        match = re.search(
            r'name="csrf_token"\s+value="([^"]+)"', resp.get_data(as_text=True)
        )
        self.assertIsNotNone(match, f"CSRF token not found on {path}")
        return match.group(1)

    def _register(
        self,
        username: str = "alice",
        email: str = "alice@example.com",
        password: str = "StrongPass1!",
        client=None,
    ):
        c = client or self.client
        token = self._get_csrf("/register", client=c)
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

    def _login(self, identifier: str, password: str, client=None, query: str = ""):
        c = client or self.client
        token = self._get_csrf("/login", client=c)
        return c.post(
            f"/login{query}",
            data={
                "csrf_token": token,
                "identifier": identifier,
                "password": password,
            },
            follow_redirects=False,
        )

    def _extract_url_path(self, email_body: str, prefix: str) -> str:
        match = re.search(rf"https?://[^/\s]+({re.escape(prefix)}[^\s]+)", email_body)
        self.assertIsNotNone(match, f"Could not find {prefix} URL in:\n{email_body}")
        return match.group(1)

    # --- Prerequisites: Auth, CSRF, Open Redirect ---

    def test_protected_routes_require_login(self):
        for route in ["/user", "/user/update-email", "/user/reset-password"]:
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/login", resp.headers["Location"])

    def test_csrf_required_on_post(self):
        resp = self.client.post(
            "/login",
            data={"identifier": "alice@example.com", "password": "StrongPass1!"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_register_logout_login_and_safe_redirect(self):
        resp = self._register()
        self.assertEqual(resp.status_code, 200)
        self.assertIn("alice@example.com", resp.get_data(as_text=True))

        # Logout
        csrf_token = self._get_csrf("/user")
        resp = self.client.post("/logout", data={"csrf_token": csrf_token}, follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("You have been logged out.", resp.get_data(as_text=True))

        # Login with unsafe external next URL must not redirect externally
        resp = self._login("alice", "StrongPass1!", query="?next=https://evil.example/phish")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], "/user")

    # --- Email Reset / Update Flow ---

    def test_email_update_and_confirmation_flow(self):
        self._register()
        mailer.clear_outbox()

        # Wrong password rejected
        csrf_token = self._get_csrf("/user")
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf_token,
                "new_email": "alice.new@example.com",
                "current_password": "WrongPassword1!",
            },
            follow_redirects=True,
        )
        self.assertIn("Current password is incorrect.", resp.get_data(as_text=True))
        self.assertEqual(len(mailer.outbox), 0)

        # Valid request sends confirmation link to new email & alert to old email
        csrf_token = self._get_csrf("/user")
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf_token,
                "new_email": "ALICE.NEW@example.com",
                "current_password": "StrongPass1!",
            },
            follow_redirects=True,
        )
        self.assertIn("confirmation link has been sent", resp.get_data(as_text=True))
        self.assertEqual(len(mailer.outbox), 2)
        self.assertEqual(mailer.outbox[0].recipient, "alice.new@example.com")
        self.assertEqual(mailer.outbox[1].recipient, "alice@example.com")

        # Email is not changed yet before confirmation
        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            self.assertEqual(user.email, "alice@example.com")
            self.assertEqual(user.pending_email, "alice.new@example.com")

        # GET on confirmation link does NOT consume token
        confirm_path = self._extract_url_path(mailer.outbox[0].body, "/user/confirm-email/")
        get_resp = self.client.get(confirm_path)
        self.assertEqual(get_resp.status_code, 200)
        self.assertIn("alice.new@example.com", get_resp.get_data(as_text=True))
        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            self.assertEqual(user.email, "alice@example.com")

        # POST confirms the email change
        confirm_csrf = self._get_csrf(confirm_path)
        post_resp = self.client.post(
            confirm_path,
            data={"csrf_token": confirm_csrf},
            follow_redirects=True,
        )
        self.assertIn("email address has been updated", post_resp.get_data(as_text=True))
        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            self.assertEqual(user.email, "alice.new@example.com")
            self.assertIsNone(user.pending_email)

        # Replay of same token is rejected
        replay_resp = self.client.get(confirm_path, follow_redirects=True)
        self.assertIn("invalid or has expired", replay_resp.get_data(as_text=True))

    def test_email_update_rejects_duplicate_and_expired_token(self):
        self._register("alice", "alice@example.com", "StrongPass1!")
        other_client = self.app.test_client()
        self._register("bob", "bob@example.com", "StrongPass1!", client=other_client)
        mailer.clear_outbox()

        # Duplicate email rejected
        csrf_token = self._get_csrf("/user")
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf_token,
                "new_email": "bob@example.com",
                "current_password": "StrongPass1!",
            },
            follow_redirects=True,
        )
        self.assertIn("already associated with another account", resp.get_data(as_text=True))

        # Request valid email change, then expire the token
        csrf_token = self._get_csrf("/user")
        self.client.post(
            "/user/update-email",
            data={
                "csrf_token": csrf_token,
                "new_email": "alice2@example.com",
                "current_password": "StrongPass1!",
            },
        )
        confirm_path = self._extract_url_path(mailer.outbox[0].body, "/user/confirm-email/")
        with self.app.app_context():
            token_record = ActionToken.query.filter_by(
                purpose=ActionToken.PURPOSE_EMAIL_CHANGE
            ).first()
            token_record.expires_at = utcnow() - timedelta(seconds=1)
            db.session.commit()

        resp = self.client.get(confirm_path, follow_redirects=True)
        self.assertIn("invalid or has expired", resp.get_data(as_text=True))

    # --- Authenticated Password Reset Flow ---

    def test_authenticated_password_reset_and_session_invalidation(self):
        self._register("alice", "alice@example.com", "StrongPass1!")

        # Second browser session logged into same account
        second_client = self.app.test_client()
        self._login("alice@example.com", "StrongPass1!", client=second_client)
        self.assertEqual(second_client.get("/user").status_code, 200)

        # Weak password rejected
        csrf_token = self._get_csrf("/user")
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": csrf_token,
                "current_password": "StrongPass1!",
                "new_password": "weak",
                "confirm_password": "weak",
            },
            follow_redirects=True,
        )
        self.assertIn("at least 8 characters", resp.get_data(as_text=True))

        # Valid password change succeeds, keeps current session, invalidates second session
        mailer.clear_outbox()
        csrf_token = self._get_csrf("/user")
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": csrf_token,
                "current_password": "StrongPass1!",
                "new_password": "NewStrongPass2@",
                "confirm_password": "NewStrongPass2@",
            },
            follow_redirects=True,
        )
        self.assertIn("Password updated successfully", resp.get_data(as_text=True))
        self.assertEqual(len(mailer.outbox), 1)
        self.assertEqual(mailer.outbox[0].recipient, "alice@example.com")

        # Current session remains authenticated
        self.assertEqual(self.client.get("/user").status_code, 200)

        # Other session is invalidated by rotated session_token
        other_resp = second_client.get("/user")
        self.assertEqual(other_resp.status_code, 302)
        self.assertIn("/login", other_resp.headers["Location"])

        # Old password no longer works; new password works
        old_login = self._login("alice@example.com", "StrongPass1!", client=second_client)
        self.assertEqual(old_login.status_code, 401)
        new_login = self._login("alice@example.com", "NewStrongPass2@", client=second_client)
        self.assertEqual(new_login.status_code, 302)

    # --- Unauthenticated Forgot-Password Token Flow ---

    def test_forgot_password_anti_enumeration_and_token_reset(self):
        self._register("alice", "alice@example.com", "StrongPass1!")
        anon_client = self.app.test_client()
        mailer.clear_outbox()

        # Non-existent email returns generic message and sends no email
        csrf_token = self._get_csrf("/forgot-password", client=anon_client)
        resp = anon_client.post(
            "/forgot-password",
            data={"csrf_token": csrf_token, "email": "nobody@example.com"},
            follow_redirects=True,
        )
        self.assertIn("If an account with that email exists", resp.get_data(as_text=True))
        self.assertEqual(len(mailer.outbox), 0)

        # Existing email returns the same generic message and sends reset link
        csrf_token = self._get_csrf("/forgot-password", client=anon_client)
        resp = anon_client.post(
            "/forgot-password",
            data={"csrf_token": csrf_token, "email": "alice@example.com"},
            follow_redirects=True,
        )
        self.assertIn("If an account with that email exists", resp.get_data(as_text=True))
        self.assertEqual(len(mailer.outbox), 1)

        reset_path = self._extract_url_path(mailer.outbox[0].body, "/reset-password/")
        reset_csrf = self._get_csrf(reset_path, client=anon_client)

        resp = anon_client.post(
            reset_path,
            data={
                "csrf_token": reset_csrf,
                "new_password": "ResetStrong3#",
                "confirm_password": "ResetStrong3#",
            },
            follow_redirects=True,
        )
        self.assertIn("Your password has been reset", resp.get_data(as_text=True))

        # Existing session on self.client is invalidated
        self.assertEqual(self.client.get("/user").status_code, 302)

        # Token cannot be reused
        reuse_resp = anon_client.get(reset_path, follow_redirects=True)
        self.assertIn("invalid or has expired", reuse_resp.get_data(as_text=True))

        # New password logs in successfully
        login_resp = self._login("alice@example.com", "ResetStrong3#", client=anon_client)
        self.assertEqual(login_resp.status_code, 302)

    # --- Rate Limiting ---

    def test_rate_limiting_enforced_when_enabled(self):
        self.app.config["RATELIMIT_ENABLED"] = True
        self.app.config["RATELIMIT_MAX_REQUESTS"] = 2
        self.app.config["RATELIMIT_WINDOW_SECONDS"] = 60

        for _ in range(2):
            resp = self._login("nobody@example.com", "WrongPass1!")
            self.assertEqual(resp.status_code, 401)

        blocked = self._login("nobody@example.com", "WrongPass1!")
        self.assertEqual(blocked.status_code, 429)


if __name__ == "__main__":
    unittest.main()
