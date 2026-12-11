import re
import unittest
from unittest.mock import patch

from app import create_app
from models import User, db
from security import generate_password_reset_token


class AccountResetTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret-key-for-unit-tests",
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "WTF_CSRF_ENABLED": True,
            }
        )
        self.client = self.app.test_client()
        with self.app.app_context():
            db.create_all()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def _get_csrf(self, client, path):
        res = client.get(path)
        self.assertEqual(res.status_code, 200)
        match = re.search(
            r'name="csrf_token"\s+value="([^"]+)"', res.get_data(as_text=True)
        )
        self.assertIsNotNone(match, f"CSRF token not found on {path}")
        return match.group(1)

    def _register(self, username="alice", email="alice@example.com", password="Password1!"):
        token = self._get_csrf(self.client, "/register")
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

    def _login(self, client=None, identifier="alice", password="Password1!"):
        client = client or self.client
        token = self._get_csrf(client, "/login")
        return client.post(
            "/login",
            data={
                "csrf_token": token,
                "identifier": identifier,
                "password": password,
            },
            follow_redirects=True,
        )

    def test_unauthenticated_endpoints_blocked(self):
        # Without CSRF token, POST returns 400; with CSRF disabled or valid token, returns 401
        app_no_csrf = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret",
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "WTF_CSRF_ENABLED": False,
            }
        )
        c = app_no_csrf.test_client()
        self.assertEqual(c.post("/user/update-email").status_code, 401)
        self.assertEqual(c.post("/user/reset-password").status_code, 401)

        # /user redirects to /login when unauthenticated
        res = self.client.get("/user", follow_redirects=False)
        self.assertEqual(res.status_code, 302)
        self.assertIn("/login", res.headers["Location"])

    def test_csrf_protection_enforced(self):
        self._register()
        self._login()
        res = self.client.post(
            "/user/update-email",
            data={"email": "new@example.com", "current_password": "Password1!"},
        )
        self.assertEqual(res.status_code, 400)

    def test_register_and_login_by_username_and_email(self):
        res = self._register()
        self.assertIn("Account created successfully", res.get_data(as_text=True))

        res = self._login(identifier="alice@example.com")
        self.assertIn("alice@example.com", res.get_data(as_text=True))

    def test_update_email_success_and_validations(self):
        self._register(username="alice", email="alice@example.com")
        self._register(username="bob", email="bob@example.com")
        self._login(identifier="alice")

        # Wrong current password
        token = self._get_csrf(self.client, "/user")
        res = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "email": "alice.new@example.com",
                "current_password": "WrongPassword1!",
            },
            follow_redirects=True,
        )
        self.assertIn("Current password is incorrect", res.get_data(as_text=True))

        # Invalid email format
        token = self._get_csrf(self.client, "/user")
        res = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "email": "not-an-email",
                "current_password": "Password1!",
            },
            follow_redirects=True,
        )
        self.assertIn("Please enter a valid email address", res.get_data(as_text=True))

        # Duplicate email owned by another user
        token = self._get_csrf(self.client, "/user")
        res = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "email": "bob@example.com",
                "current_password": "Password1!",
            },
            follow_redirects=True,
        )
        self.assertIn("already in use", res.get_data(as_text=True))

        # Valid email update
        token = self._get_csrf(self.client, "/user")
        with patch("app.send_email") as mock_send:
            res = self.client.post(
                "/user/update-email",
                data={
                    "csrf_token": token,
                    "email": "Alice.New@Example.com",
                    "current_password": "Password1!",
                },
                follow_redirects=True,
            )
            self.assertEqual(mock_send.call_count, 2)

        self.assertIn("Email address updated successfully", res.get_data(as_text=True))
        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            self.assertEqual(user.email, "alice.new@example.com")

    def test_authenticated_password_reset_and_session_invalidation(self):
        self._register(username="alice", email="alice@example.com", password="Password1!")

        # Log in from two separate clients (simulating two devices)
        client_a = self.app.test_client()
        client_b = self.app.test_client()
        self._login(client=client_a, identifier="alice", password="Password1!")
        self._login(client=client_b, identifier="alice", password="Password1!")

        # Weak password rejected
        token = self._get_csrf(client_a, "/user")
        res = client_a.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "Password1!",
                "new_password": "weak",
                "confirm_password": "weak",
            },
            follow_redirects=True,
        )
        self.assertIn("at least 8 characters", res.get_data(as_text=True))

        # Valid password reset on client_a
        token = self._get_csrf(client_a, "/user")
        res = client_a.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "Password1!",
                "new_password": "NewPassword2@",
                "confirm_password": "NewPassword2@",
            },
            follow_redirects=True,
        )
        self.assertIn("Password updated successfully", res.get_data(as_text=True))

        # client_a stays logged in
        self.assertEqual(client_a.get("/user").status_code, 200)

        # client_b's session is invalidated and redirected to /login
        res_b = client_b.get("/user", follow_redirects=False)
        self.assertEqual(res_b.status_code, 302)
        self.assertIn("/login", res_b.headers["Location"])

        # Old password no longer works; new password works
        client_c = self.app.test_client()
        res_old = self._login(client=client_c, identifier="alice", password="Password1!")
        self.assertIn("Invalid username/email or password", res_old.get_data(as_text=True))

        res_new = self._login(client=client_c, identifier="alice", password="NewPassword2@")
        self.assertIn("Logged in successfully", res_new.get_data(as_text=True))

    def test_forgot_password_token_flow_and_single_use(self):
        self._register(username="alice", email="alice@example.com", password="Password1!")

        # Request reset for non-existent email returns same generic message
        token = self._get_csrf(self.client, "/forgot-password")
        res = self.client.post(
            "/forgot-password",
            data={"csrf_token": token, "email": "nobody@example.com"},
            follow_redirects=True,
        )
        self.assertIn(
            "If an account with that email exists", res.get_data(as_text=True)
        )

        # Request reset for existing email sends reset link
        token = self._get_csrf(self.client, "/forgot-password")
        with patch("app.send_email") as mock_send:
            res = self.client.post(
                "/forgot-password",
                data={"csrf_token": token, "email": "alice@example.com"},
                follow_redirects=True,
            )
            self.assertEqual(mock_send.call_count, 1)
            body = mock_send.call_args[0][2]

        match = re.search(r"/reset-password/([^\s]+)", body)
        self.assertIsNotNone(match)
        reset_token = match.group(1)

        # Complete reset with valid token
        csrf_tok = self._get_csrf(self.client, f"/reset-password/{reset_token}")
        res = self.client.post(
            f"/reset-password/{reset_token}",
            data={
                "csrf_token": csrf_tok,
                "new_password": "ResetPass9#",
                "confirm_password": "ResetPass9#",
            },
            follow_redirects=True,
        )
        self.assertIn("Your password has been reset", res.get_data(as_text=True))

        # Replaying the same token fails because session_version changed
        res_replay = self.client.get(
            f"/reset-password/{reset_token}", follow_redirects=True
        )
        self.assertIn("no longer valid", res_replay.get_data(as_text=True))

        # New password works for login
        res_login = self._login(identifier="alice", password="ResetPass9#")
        self.assertIn("Logged in successfully", res_login.get_data(as_text=True))

    def test_tampered_reset_token_rejected(self):
        self._register(username="alice", email="alice@example.com")
        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            valid_token = generate_password_reset_token(
                self.app.config["SECRET_KEY"], user.id, user.session_version
            )
        tampered = valid_token + "tampered"
        res = self.client.get(f"/reset-password/{tampered}", follow_redirects=True)
        self.assertIn("Invalid password reset link", res.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
