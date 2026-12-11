import re
import unittest

from app import create_app
from models import User, db
from security import generate_reset_token


class AccountManagementTestCase(unittest.TestCase):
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

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def _get_csrf_token(self, path: str, client=None) -> str:
        c = client or self.client
        resp = c.get(path)
        self.assertEqual(resp.status_code, 200)
        match = re.search(
            r'name="csrf_token"\s+value="([^"]+)"', resp.get_data(as_text=True)
        )
        self.assertIsNotNone(match, f"CSRF token not found in {path}")
        return match.group(1)

    def _register(
        self,
        username="alice",
        email="alice@example.com",
        password="Password1",
        confirm_password=None,
        client=None,
    ):
        c = client or self.client
        token = self._get_csrf_token("/register", client=c)
        return c.post(
            "/register",
            data={
                "csrf_token": token,
                "username": username,
                "email": email,
                "password": password,
                "confirm_password": password
                if confirm_password is None
                else confirm_password,
            },
            follow_redirects=True,
        )

    def _login(self, identifier="alice", password="Password1", client=None):
        c = client or self.client
        token = self._get_csrf_token("/login", client=c)
        return c.post(
            "/login",
            data={
                "csrf_token": token,
                "identifier": identifier,
                "password": password,
            },
            follow_redirects=True,
        )

    def test_register_and_login_flow(self):
        resp = self._register()
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Account created successfully.", resp.data)
        self.assertIn(b"alice@example.com", resp.data)

        # Logout
        csrf_token = self._get_csrf_token("/user")
        resp = self.client.post(
            "/logout", data={"csrf_token": csrf_token}, follow_redirects=True
        )
        self.assertIn(b"You have been logged out.", resp.data)

        # Login with email (case-insensitive)
        resp = self._login(identifier="ALICE@EXAMPLE.COM", password="Password1")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Logged in successfully.", resp.data)

    def test_registration_validation(self):
        # Weak password
        resp = self._register(password="weak", confirm_password="weak")
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"at least 8 characters", resp.data)

        # Mismatched passwords
        resp = self._register(password="Password1", confirm_password="Password2")
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"Passwords do not match", resp.data)

        # Invalid email
        resp = self._register(email="not-an-email")
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"valid email", resp.data)

    def test_unauthorized_access(self):
        # Unauthenticated /user redirects to login
        resp = self.client.get("/user", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

        # Unauthenticated POSTs with valid CSRF token return 401
        token = self._get_csrf_token("/login")
        resp_email = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "new@example.com",
                "current_password": "Password1",
            },
        )
        self.assertEqual(resp_email.status_code, 401)

        resp_pw = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "Password1",
                "new_password": "NewPassword1",
                "confirm_password": "NewPassword1",
            },
        )
        self.assertEqual(resp_pw.status_code, 401)

    def test_csrf_protection_enforced(self):
        self._register()
        resp = self.client.post(
            "/user/update-email",
            data={
                "new_email": "hacker@example.com",
                "current_password": "Password1",
            },
        )
        self.assertEqual(resp.status_code, 400)

    def test_update_email_success_and_errors(self):
        self._register(username="alice", email="alice@example.com")
        other_client = self.app.test_client()
        self._register(username="bob", email="bob@example.com", client=other_client)

        # Wrong current password
        token = self._get_csrf_token("/user")
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "alice.new@example.com",
                "current_password": "WrongPassword1",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Current password is incorrect.", resp.data)

        # Duplicate email owned by another user
        token = self._get_csrf_token("/user")
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "bob@example.com",
                "current_password": "Password1",
            },
            follow_redirects=True,
        )
        self.assertIn(b"already in use", resp.data)

        # Invalid email format
        token = self._get_csrf_token("/user")
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "bad-email",
                "current_password": "Password1",
            },
            follow_redirects=True,
        )
        self.assertIn(b"valid email address", resp.data)

        # Same email as current
        token = self._get_csrf_token("/user")
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "alice@example.com",
                "current_password": "Password1",
            },
            follow_redirects=True,
        )
        self.assertIn(b"must be different", resp.data)

        # Valid update
        token = self._get_csrf_token("/user")
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "Alice.New@Example.com",
                "current_password": "Password1",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Your email address has been updated.", resp.data)
        self.assertIn(b"alice.new@example.com", resp.data)

        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            self.assertEqual(user.email, "alice.new@example.com")

    def test_reset_password_and_session_invalidation(self):
        self._register(username="alice", email="alice@example.com", password="Password1")

        # Open a second session for the same user
        second_client = self.app.test_client()
        self._login(identifier="alice", password="Password1", client=second_client)
        self.assertEqual(second_client.get("/user").status_code, 200)

        # Wrong current password
        token = self._get_csrf_token("/user")
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "WrongPassword1",
                "new_password": "NewPassword2",
                "confirm_password": "NewPassword2",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Current password is incorrect.", resp.data)

        # Weak new password
        token = self._get_csrf_token("/user")
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "Password1",
                "new_password": "short",
                "confirm_password": "short",
            },
            follow_redirects=True,
        )
        self.assertIn(b"at least 8 characters", resp.data)

        # Valid password reset
        token = self._get_csrf_token("/user")
        resp = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "Password1",
                "new_password": "NewPassword2",
                "confirm_password": "NewPassword2",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Your password has been updated.", resp.data)

        # Current session remains authenticated
        self.assertEqual(self.client.get("/user").status_code, 200)

        # Second session was invalidated by session_version bump
        resp_second = second_client.get("/user", follow_redirects=False)
        self.assertEqual(resp_second.status_code, 302)
        self.assertIn("/login", resp_second.headers["Location"])

        # New password works for login, old password does not
        resp_old = self._login(
            identifier="alice", password="Password1", client=second_client
        )
        self.assertEqual(resp_old.status_code, 401)

        resp_new = self._login(
            identifier="alice", password="NewPassword2", client=second_client
        )
        self.assertEqual(resp_new.status_code, 200)
        self.assertIn(b"Logged in successfully.", resp_new.data)

    def test_forgot_password_token_flow_and_single_use(self):
        self._register(username="alice", email="alice@example.com", password="Password1")

        # Non-enumeration on forgot-password
        anon = self.app.test_client()
        token = self._get_csrf_token("/forgot-password", client=anon)
        resp = anon.post(
            "/forgot-password",
            data={"csrf_token": token, "email": "nonexistent@example.com"},
            follow_redirects=True,
        )
        self.assertIn(b"If an account with that email exists", resp.data)

        # Generate valid reset token
        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            reset_token = generate_reset_token(user, self.app.config["SECRET_KEY"])

        # Tampered token rejected
        resp_bad = anon.get("/reset-password/invalid-token", follow_redirects=True)
        self.assertIn(b"invalid or has expired", resp_bad.data)

        # Valid token resets password
        csrf_token = self._get_csrf_token(
            f"/reset-password/{reset_token}", client=anon
        )
        resp_reset = anon.post(
            f"/reset-password/{reset_token}",
            data={
                "csrf_token": csrf_token,
                "new_password": "ResetPassword9",
                "confirm_password": "ResetPassword9",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Your password has been reset.", resp_reset.data)

        # Reusing the same token fails (single-use)
        resp_reuse = anon.get(
            f"/reset-password/{reset_token}", follow_redirects=True
        )
        self.assertIn(b"invalid or has expired", resp_reuse.data)

        # Can log in with the new password
        resp_login = self._login(
            identifier="alice", password="ResetPassword9", client=anon
        )
        self.assertEqual(resp_login.status_code, 200)
        self.assertIn(b"Logged in successfully.", resp_login.data)


if __name__ == "__main__":
    unittest.main()
