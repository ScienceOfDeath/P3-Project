from datetime import timedelta
import re
import unittest

from app import create_app
from models import PasswordResetToken, User, db, utcnow_naive


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found in HTML response")
    return match.group(1)


class WebAppTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret-key-for-unit-tests",
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "WTF_CSRF_ENABLED": True,
                "MAIL_OUTBOX": [],
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def register_user(
        self,
        username="alice",
        email="alice@example.com",
        password="Password1!",
        confirm_password=None,
    ):
        if confirm_password is None:
            confirm_password = password
        resp = self.client.get("/register")
        token = extract_csrf_token(resp.get_data(as_text=True))
        return self.client.post(
            "/register",
            data={
                "csrf_token": token,
                "username": username,
                "email": email,
                "password": password,
                "confirm_password": confirm_password,
            },
            follow_redirects=True,
        )

    def login_user(self, identifier="alice", password="Password1!"):
        resp = self.client.get("/login")
        token = extract_csrf_token(resp.get_data(as_text=True))
        return self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "identifier": identifier,
                "password": password,
            },
            follow_redirects=True,
        )

    def logout_user(self):
        resp = self.client.get("/user")
        token = extract_csrf_token(resp.get_data(as_text=True))
        return self.client.post(
            "/logout",
            data={"csrf_token": token},
            follow_redirects=True,
        )

    def test_unauthenticated_access(self):
        resp = self.client.get("/user")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

        # Missing CSRF token -> 400
        self.assertEqual(self.client.post("/user/update-email").status_code, 400)
        self.assertEqual(self.client.post("/user/reset-password").status_code, 400)

        # Valid CSRF token, but unauthenticated -> 401
        login_page = self.client.get("/login").get_data(as_text=True)
        token = extract_csrf_token(login_page)
        resp_email = self.client.post(
            "/user/update-email",
            data={"csrf_token": token, "new_email": "x@example.com", "current_password": "Password1!"},
        )
        self.assertEqual(resp_email.status_code, 401)

        resp_pw = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "Password1!",
                "new_password": "NewPassword2!",
                "confirm_password": "NewPassword2!",
            },
        )
        self.assertEqual(resp_pw.status_code, 401)

    def test_register_login_logout_flow(self):
        resp = self.register_user()
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Account created successfully.", resp.get_data(as_text=True))

        # Logout
        resp = self.logout_user()
        self.assertIn("You have been logged out.", resp.get_data(as_text=True))

        # Login with email
        resp = self.login_user(identifier="alice@example.com", password="Password1!")
        self.assertIn("Logged in successfully.", resp.get_data(as_text=True))

        # Logout and test invalid login
        self.logout_user()
        resp = self.login_user(identifier="alice", password="WrongPassword1!")
        self.assertEqual(resp.status_code, 401)
        self.assertIn("Invalid username/email or password.", resp.get_data(as_text=True))

    def test_update_email_success_and_validations(self):
        # Create second user to test duplicate email rejection
        self.register_user(username="bob", email="bob@example.com", password="Password1!")
        self.logout_user()
        self.register_user(username="alice", email="alice@example.com", password="Password1!")

        user_page = self.client.get("/user").get_data(as_text=True)
        token = extract_csrf_token(user_page)

        # Wrong current password
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "alice.new@example.com",
                "current_password": "WrongPassword1!",
            },
            follow_redirects=True,
        )
        self.assertIn("Current password is incorrect.", resp.get_data(as_text=True))

        # Invalid email format
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "not-an-email",
                "current_password": "Password1!",
            },
            follow_redirects=True,
        )
        self.assertIn("Please enter a valid email address.", resp.get_data(as_text=True))

        # Duplicate email
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "bob@example.com",
                "current_password": "Password1!",
            },
            follow_redirects=True,
        )
        self.assertIn("already associated with another account", resp.get_data(as_text=True))

        # Same email
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "alice@example.com",
                "current_password": "Password1!",
            },
            follow_redirects=True,
        )
        self.assertIn("different from your current email", resp.get_data(as_text=True))

        # Valid email update
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "Alice.New@Example.com",
                "current_password": "Password1!",
            },
            follow_redirects=True,
        )
        body = resp.get_data(as_text=True)
        self.assertIn("Your email address has been updated.", body)
        self.assertIn("alice.new@example.com", body)

        with self.app.app_context():
            alice = User.query.filter_by(username="alice").first()
            self.assertEqual(alice.email, "alice.new@example.com")

        # Notification sent to old email address
        outbox = self.app.config["MAIL_OUTBOX"]
        self.assertEqual(len(outbox), 1)
        self.assertEqual(outbox[0]["to"], "alice@example.com")

    def test_reset_password_authenticated(self):
        self.register_user(username="alice", email="alice@example.com", password="Password1!")
        token = extract_csrf_token(self.client.get("/user").get_data(as_text=True))

        # Wrong current password
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "WrongPassword1!",
                "new_password": "NewPassword2!",
                "confirm_password": "NewPassword2!",
            },
            follow_redirects=True,
        )
        self.assertIn("Current password is incorrect.", resp.get_data(as_text=True))

        # Mismatched confirmation
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "Password1!",
                "new_password": "NewPassword2!",
                "confirm_password": "DifferentPassword2!",
            },
            follow_redirects=True,
        )
        self.assertIn("New passwords do not match.", resp.get_data(as_text=True))

        # Weak password
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "Password1!",
                "new_password": "weak",
                "confirm_password": "weak",
            },
            follow_redirects=True,
        )
        self.assertIn("at least 8 characters", resp.get_data(as_text=True))

        # Same as current password
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "Password1!",
                "new_password": "Password1!",
                "confirm_password": "Password1!",
            },
            follow_redirects=True,
        )
        self.assertIn("different from your current password", resp.get_data(as_text=True))

        # Valid password change
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "Password1!",
                "new_password": "NewPassword2!",
                "confirm_password": "NewPassword2!",
            },
            follow_redirects=True,
        )
        self.assertIn("Your password has been updated.", resp.get_data(as_text=True))

        # Verify old password fails and new password succeeds
        self.logout_user()
        resp_old = self.login_user(identifier="alice", password="Password1!")
        self.assertEqual(resp_old.status_code, 401)

        resp_new = self.login_user(identifier="alice", password="NewPassword2!")
        self.assertIn("Logged in successfully.", resp_new.get_data(as_text=True))

    def test_forgot_password_token_flow(self):
        self.register_user(username="alice", email="alice@example.com", password="Password1!")
        self.logout_user()

        # Unknown email: generic message, no email sent
        forgot_page = self.client.get("/forgot-password").get_data(as_text=True)
        token = extract_csrf_token(forgot_page)
        resp = self.client.post(
            "/forgot-password",
            data={"csrf_token": token, "email": "nobody@example.com"},
            follow_redirects=True,
        )
        self.assertIn("If an account with that email exists", resp.get_data(as_text=True))
        self.assertEqual(len(self.app.config["MAIL_OUTBOX"]), 0)

        # Known email: sends reset link
        forgot_page = self.client.get("/forgot-password").get_data(as_text=True)
        token = extract_csrf_token(forgot_page)
        resp = self.client.post(
            "/forgot-password",
            data={"csrf_token": token, "email": "alice@example.com"},
            follow_redirects=True,
        )
        self.assertIn("If an account with that email exists", resp.get_data(as_text=True))
        self.assertEqual(len(self.app.config["MAIL_OUTBOX"]), 1)

        email_body = self.app.config["MAIL_OUTBOX"][0]["body"]
        match = re.search(r"/reset-password/([A-Za-z0-9_-]+)", email_body)
        self.assertIsNotNone(match)
        raw_reset_token = match.group(1)

        # Verify raw token is not stored in plaintext in DB
        with self.app.app_context():
            record = PasswordResetToken.query.first()
            self.assertNotEqual(record.token_hash, raw_reset_token)
            self.assertEqual(record.token_hash, PasswordResetToken.hash_token(raw_reset_token))

        # Use reset token
        reset_page = self.client.get(f"/reset-password/{raw_reset_token}").get_data(as_text=True)
        csrf_token = extract_csrf_token(reset_page)
        resp = self.client.post(
            f"/reset-password/{raw_reset_token}",
            data={
                "csrf_token": csrf_token,
                "new_password": "ResetPassword9!",
                "confirm_password": "ResetPassword9!",
            },
            follow_redirects=True,
        )
        self.assertIn("Your password has been reset.", resp.get_data(as_text=True))

        # Reusing the same token must fail
        resp_reuse = self.client.get(f"/reset-password/{raw_reset_token}", follow_redirects=True)
        self.assertIn("invalid or has expired", resp_reuse.get_data(as_text=True))

        # Login with new password works
        resp_login = self.login_user(identifier="alice", password="ResetPassword9!")
        self.assertIn("Logged in successfully.", resp_login.get_data(as_text=True))

    def test_expired_reset_token_rejected(self):
        self.register_user(username="alice", email="alice@example.com", password="Password1!")
        self.logout_user()

        with self.app.app_context():
            alice = User.query.filter_by(username="alice").first()
            record, raw_token = PasswordResetToken.create_for_user(alice, ttl_minutes=30)
            record.expires_at = utcnow_naive() - timedelta(minutes=1)
            db.session.commit()

        resp = self.client.get(f"/reset-password/{raw_token}", follow_redirects=True)
        self.assertIn("invalid or has expired", resp.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
