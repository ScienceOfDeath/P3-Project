from datetime import timedelta
import re
import unittest

from app import create_app
from models import PasswordResetToken, User, db, utcnow


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found in HTML response")
    return match.group(1)


class AccountManagementTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "SECRET_KEY": "test-secret-key-for-unit-tests-only",
                "WTF_CSRF_ENABLED": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def register_user(
        self,
        username: str = "alice",
        email: str = "alice@example.com",
        password: str = "SecurePass1",
        client=None,
    ):
        c = client or self.client
        page = c.get("/register")
        token = extract_csrf_token(page.get_data(as_text=True))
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

    def login_user(self, identifier: str = "alice", password: str = "SecurePass1", client=None):
        c = client or self.client
        page = c.get("/login")
        token = extract_csrf_token(page.get_data(as_text=True))
        return c.post(
            "/login",
            data={
                "csrf_token": token,
                "identifier": identifier,
                "password": password,
            },
            follow_redirects=True,
        )

    def test_unauthenticated_endpoints_return_401_or_redirect(self) -> None:
        # Without CSRF token, CSRFProtect returns 400; test with a valid CSRF token from /login
        login_page = self.client.get("/login")
        token = extract_csrf_token(login_page.get_data(as_text=True))

        resp_email = self.client.post(
            "/user/update-email",
            data={"csrf_token": token, "new_email": "x@example.com", "current_password": "x"},
        )
        self.assertEqual(resp_email.status_code, 401)

        resp_pw = self.client.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "x",
                "new_password": "NewPassword1",
                "confirm_password": "NewPassword1",
            },
        )
        self.assertEqual(resp_pw.status_code, 401)

        # Missing CSRF token is rejected with 400
        resp_no_csrf = self.client.post("/user/update-email", data={"new_email": "x@example.com"})
        self.assertEqual(resp_no_csrf.status_code, 400)

    def test_register_login_and_logout(self) -> None:
        resp = self.register_user()
        self.assertIn("Account created successfully", resp.get_data(as_text=True))

        resp = self.login_user()
        self.assertIn("Logged in successfully", resp.get_data(as_text=True))
        self.assertIn("alice@example.com", resp.get_data(as_text=True))

        token = extract_csrf_token(resp.get_data(as_text=True))
        resp = self.client.post("/logout", data={"csrf_token": token}, follow_redirects=True)
        self.assertIn("You have been logged out", resp.get_data(as_text=True))

    def test_update_email_flow(self) -> None:
        self.register_user("alice", "alice@example.com", "SecurePass1")
        self.register_user("bob", "bob@example.com", "SecurePass2")
        self.login_user("alice", "SecurePass1")

        # Wrong current password
        page = self.client.get("/user")
        token = extract_csrf_token(page.get_data(as_text=True))
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "alice.new@example.com",
                "current_password": "WrongPassword1",
            },
            follow_redirects=True,
        )
        self.assertIn("Current password is incorrect", resp.get_data(as_text=True))

        # Duplicate email
        token = extract_csrf_token(resp.get_data(as_text=True))
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "bob@example.com",
                "current_password": "SecurePass1",
            },
            follow_redirects=True,
        )
        self.assertIn("already in use", resp.get_data(as_text=True))

        # Invalid email format
        token = extract_csrf_token(resp.get_data(as_text=True))
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "not-an-email",
                "current_password": "SecurePass1",
            },
            follow_redirects=True,
        )
        self.assertIn("valid email address", resp.get_data(as_text=True))

        # Successful email update (also tests normalization to lowercase)
        token = extract_csrf_token(resp.get_data(as_text=True))
        resp = self.client.post(
            "/user/update-email",
            data={
                "csrf_token": token,
                "new_email": "Alice.New@Example.com",
                "current_password": "SecurePass1",
            },
            follow_redirects=True,
        )
        self.assertIn("Email address updated successfully", resp.get_data(as_text=True))
        self.assertIn("alice.new@example.com", resp.get_data(as_text=True))

        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            self.assertEqual(user.email, "alice.new@example.com")

    def test_authenticated_password_reset_and_session_invalidation(self) -> None:
        self.register_user("alice", "alice@example.com", "SecurePass1")

        # Log in from two separate sessions (clients)
        client1 = self.app.test_client()
        client2 = self.app.test_client()
        self.login_user("alice", "SecurePass1", client=client1)
        self.login_user("alice", "SecurePass1", client=client2)

        # Reset password on client1
        page = client1.get("/user")
        token = extract_csrf_token(page.get_data(as_text=True))
        resp = client1.post(
            "/user/reset-password",
            data={
                "csrf_token": token,
                "current_password": "SecurePass1",
                "new_password": "NewSecurePass2",
                "confirm_password": "NewSecurePass2",
            },
            follow_redirects=True,
        )
        self.assertIn("Password updated successfully", resp.get_data(as_text=True))

        # client1 remains authenticated
        self.assertEqual(client1.get("/user").status_code, 200)

        # client2's session is invalidated and redirected to /login
        resp_c2 = client2.get("/user")
        self.assertEqual(resp_c2.status_code, 302)
        self.assertIn("/login", resp_c2.headers["Location"])

        # Old password no longer works, new password works
        client3 = self.app.test_client()
        resp_old = self.login_user("alice", "SecurePass1", client=client3)
        self.assertIn("Invalid credentials", resp_old.get_data(as_text=True))

        resp_new = self.login_user("alice", "NewSecurePass2", client=client3)
        self.assertIn("Logged in successfully", resp_new.get_data(as_text=True))

    def test_forgot_password_token_flow(self) -> None:
        self.register_user("alice", "alice@example.com", "SecurePass1")

        # Unknown email returns generic success message (no user enumeration)
        page = self.client.get("/forgot-password")
        token = extract_csrf_token(page.get_data(as_text=True))
        resp_unknown = self.client.post(
            "/forgot-password",
            data={"csrf_token": token, "email": "nobody@example.com"},
            follow_redirects=True,
        )
        self.assertIn("If an account with that email exists", resp_unknown.get_data(as_text=True))

        # Create a real reset token for alice
        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            _, raw_token = PasswordResetToken.create_for_user(user, ttl_minutes=30)
            db.session.commit()

        # Use the reset token to set a new password
        reset_page = self.client.get(f"/reset-password/{raw_token}")
        self.assertEqual(reset_page.status_code, 200)
        csrf_tok = extract_csrf_token(reset_page.get_data(as_text=True))

        resp_reset = self.client.post(
            f"/reset-password/{raw_token}",
            data={
                "csrf_token": csrf_tok,
                "new_password": "RecoveredPass9",
                "confirm_password": "RecoveredPass9",
            },
            follow_redirects=True,
        )
        self.assertIn("Your password has been reset", resp_reset.get_data(as_text=True))

        # Reusing the same token must fail
        resp_reuse = self.client.get(f"/reset-password/{raw_token}", follow_redirects=True)
        self.assertIn("invalid or has expired", resp_reuse.get_data(as_text=True))

        # Logging in with the recovered password succeeds
        resp_login = self.login_user("alice", "RecoveredPass9")
        self.assertIn("Logged in successfully", resp_login.get_data(as_text=True))

        # Expired token must fail
        with self.app.app_context():
            user = User.query.filter_by(username="alice").first()
            rec, expired_raw = PasswordResetToken.create_for_user(user, ttl_minutes=30)
            rec.expires_at = utcnow() - timedelta(minutes=1)
            db.session.commit()

        resp_expired = self.client.get(f"/reset-password/{expired_raw}", follow_redirects=True)
        self.assertIn("invalid or has expired", resp_expired.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
