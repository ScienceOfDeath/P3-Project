import re
import tempfile
import time
import unittest
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from werkzeug.security import check_password_hash

from account_db import get_db
from app import create_app


class AccountFlowsTest(unittest.TestCase):
    old_password = "Old account passphrase"
    new_password = "New account passphrase"
    address = "owner@example.com"
    new_address = "new.owner@example.com"

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "test-secret-only-not-for-use-in-production",
            "APP_BASE_URL": "http://localhost",
            "DATABASE": str(self.root / "accounts.sqlite3"),
            "MAIL_MODE": "file",
            "MAIL_DIRECTORY": str(self.root / "mail"),
            "MAIL_FROM": "accounts@example.test",
        })
        self.addCleanup(self.app.extensions["account_mail"][0].shutdown)
        self.client = self.app.test_client()
        mock_mail = patch("app.send_mail")
        self.mail = mock_mail.start()
        self.addCleanup(mock_mail.stop)

    def form_post(self, page, client=None, **data):
        client = client or self.client
        form = client.get(page)
        self.assertEqual(form.status_code, 200)
        csrf = re.search(rb'name="csrf_token" value="([^"]+)"', form.data).group(1).decode()
        data["csrf_token"] = csrf
        return client.post(urlsplit(page).path, data=data)

    def mail_link(self, address):
        recipient, _, body = self.mail.call_args.args
        self.assertEqual(recipient, address)
        link = urlsplit(re.search(r"http://localhost[^\s]+", body).group())
        return link.path + "?" + link.query, parse_qs(link.query)["token"][0]

    def register_user(self, address=None):
        address = address or self.address
        self.assertEqual(self.form_post("/register", email=address).status_code, 303)
        page, token = self.mail_link(address)
        self.assertEqual(self.form_post(
            page, token=token, password=self.old_password, confirm_password=self.old_password
        ).status_code, 303)

    def sign_in(self, client=None, address=None, password=None):
        return self.form_post(
            "/login", client, email=address or self.address, password=password or self.old_password
        )

    def test_email_changes_after_confirmation_and_revokes_sessions_and_old_reset_links(self):
        self.assertEqual(self.client.get("/user").location, "/login")
        self.register_user()
        self.assertEqual(self.sign_in().location, "/user")
        second_browser = self.app.test_client()
        self.assertEqual(self.sign_in(second_browser).location, "/user")

        self.form_post("/user/reset-password", email=self.address)
        reset_page, _ = self.mail_link(self.address)
        self.mail.reset_mock()
        wrong_password = self.form_post(
            "/user/update-email", email=self.new_address, current_password="wrong"
        )
        self.assertEqual(wrong_password.status_code, 400)
        self.mail.assert_not_called()

        self.form_post("/user/update-email", email=self.new_address, current_password=self.old_password)
        page, token = self.mail_link(self.new_address)
        self.assertEqual(self.client.get(page).status_code, 200)
        self.assertIn(self.address.encode(), self.client.get("/user").data)
        separate_device = self.app.test_client()
        self.assertEqual(self.form_post(page, separate_device, token=token).location, "/login")
        self.assertEqual(self.mail.call_args.args[0], self.address)
        self.assertEqual(self.client.get(page).status_code, 400)
        self.assertEqual(self.client.get(reset_page).status_code, 400)
        self.assertEqual(self.client.get("/user").location, "/login")
        self.assertEqual(second_browser.get("/user").location, "/login")

        self.assertEqual(self.sign_in().status_code, 400)
        self.assertEqual(self.sign_in(address=self.new_address).location, "/user")
        self.assertIn(self.new_address.encode(), self.client.get("/user").data)

    def test_password_reset_is_single_use_and_revokes_sessions(self):
        self.register_user()
        self.sign_in()
        anonymous = self.app.test_client()
        self.mail.reset_mock()
        missing = self.form_post("/user/reset-password", anonymous, email="unknown@example.com")
        self.mail.assert_not_called()
        known = self.form_post("/user/reset-password", anonymous, email=self.address)
        self.assertEqual(missing.status_code, known.status_code)
        self.assertEqual(missing.location, known.location)
        self.assertEqual(missing.data, known.data)
        page, token = self.mail_link(self.address)

        with self.app.app_context():
            stored = get_db().execute("SELECT digest FROM account_tokens").fetchone()["digest"]
            self.assertNotEqual(stored, token)
        self.assertEqual(anonymous.get("/user/update-email/confirm?token=" + token).status_code, 400)
        self.assertEqual(anonymous.post(urlsplit(page).path, data={"token": token}).status_code, 400)
        self.assertEqual(self.form_post(
            page, anonymous, token=token, password=self.new_password, confirm_password="mismatch"
        ).status_code, 400)
        self.assertEqual(self.form_post(
            page, anonymous, token=token, password=self.new_password, confirm_password=self.new_password
        ).location, "/login")

        self.assertEqual(self.client.get("/user").location, "/login")
        self.assertEqual(anonymous.get(page).status_code, 400)
        self.assertEqual(self.sign_in().status_code, 400)
        self.assertEqual(self.sign_in(password=self.new_password).location, "/user")
        with self.app.app_context():
            password_hash = get_db().execute("SELECT password_hash FROM users").fetchone()["password_hash"]
            self.assertTrue(check_password_hash(password_hash, self.new_password))

    def test_expired_link_and_repeated_requests(self):
        self.register_user()
        self.mail.reset_mock()
        for _ in range(4):
            self.form_post("/user/reset-password", email=self.address)
        self.assertEqual(self.mail.call_count, 3)
        page, _ = self.mail_link(self.address)
        with self.app.app_context():
            db = get_db()
            db.execute("UPDATE account_tokens SET expires_at = ?", (int(time.time()) - 1,))
            db.commit()
        self.assertEqual(self.client.get(page).status_code, 400)
        self.assertEqual(self.sign_in().location, "/user")

    def test_address_claimed_after_change_request_cannot_replace_another_account(self):
        self.register_user()
        self.sign_in()
        self.form_post("/user/update-email", email=self.new_address, current_password=self.old_password)
        page, token = self.mail_link(self.new_address)
        self.register_user(self.new_address)

        self.assertEqual(self.form_post(page, token=token).status_code, 400)
        self.assertIn(self.address.encode(), self.client.get("/user").data)
        second_browser = self.app.test_client()
        self.assertEqual(self.sign_in(second_browser, address=self.new_address).location, "/user")

    def test_local_delivery_creates_message(self):
        from account_mail import send_mail

        with self.app.app_context():
            send_mail(self.address, "Test message", "Local delivery")
        self.app.extensions["account_mail"][0].shutdown()
        (message_path,) = (self.root / "mail").glob("*.eml")
        message = BytesParser(policy=policy.default).parsebytes(message_path.read_bytes())
        self.assertEqual(message["To"], self.address)
        self.assertEqual(message.get_content().strip(), "Local delivery")
