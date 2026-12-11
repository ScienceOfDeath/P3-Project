import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from app import app, get_db


class AccountTests(unittest.TestCase):
    email = "alice@example.com"
    password = "original-passphrase"
    new_password = "replacement-passphrase"

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(app.config, {
            "TESTING": True,
            "SECRET_KEY": "test-key",
            "DATABASE": Path(directory) / "accounts.sqlite3",
            "PUBLIC_ORIGIN": "https://accounts.example.com",
        }))
        self.enterContext(patch.dict("os.environ", {
            "SMTP_HOST": "smtp.example.com",
            "MAIL_FROM": "accounts@example.com",
            "SMTP_SECURITY": "starttls",
            "SMTP_USERNAME": "",
        }))
        self.smtp = self.enterContext(patch("account_mail.smtplib.SMTP"))
        self.runner = app.test_cli_runner()
        self.run_command("init-db")
        self.run_command("create-user", self.email, "--password", self.password)
        self.client = app.test_client()

    def run_command(self, *args):
        result = self.runner.invoke(args=list(args))
        self.assertEqual(result.exit_code, 0, (result.output, result.exception))

    def post_form(self, client, path, **fields):
        page = client.get(path)
        self.assertEqual(page.status_code, 200)
        token = re.search(rb'name="csrf_token" value="([^"]+)"', page.data).group(1).decode()
        return client.post(path, data={"csrf_token": token, **fields})

    def login(self, client, email=None, password=None):
        return self.post_form(client, "/login", email=email or self.email,
                              password=password or self.password)

    def delivered_mail(self):
        self.run_command("mail-worker", "--once")
        server = self.smtp.return_value
        server.starttls.assert_called()
        messages = [call.args[0] for call in server.send_message.call_args_list]
        server.send_message.reset_mock()
        return messages

    def link(self, mail):
        url = urlsplit(re.search(r"https://\S+", mail.get_content()).group())
        self.assertEqual(url.netloc, "accounts.example.com")
        return url.path

    def test_confirm_email_revokes_sessions_and_notifies_previous_address(self):
        self.assertEqual(self.login(self.client).status_code, 302)
        second_browser = app.test_client()
        self.assertEqual(self.login(second_browser).status_code, 302)
        new_email = "new@example.com"
        route = "/user/update-email"
        self.assertEqual(self.post_form(
            self.client, route, email=new_email, current_password="wrong",
        ).status_code, 400)
        self.assertEqual(self.post_form(
            self.client, route, email=new_email, current_password=self.password,
        ).status_code, 302)
        confirmation, = self.delivered_mail()
        self.assertEqual(confirmation["To"], new_email)
        link = self.link(confirmation)
        self.assertEqual(self.client.get(link).status_code, 200)
        self.assertIn(self.email.encode(), self.client.get("/user").data)
        self.assertEqual(self.post_form(self.client, link).status_code, 302)
        self.assertEqual(self.client.get(link).status_code, 404)
        self.assertEqual(second_browser.get("/user").location, "/login")
        notification, = self.delivered_mail()
        self.assertEqual(notification["To"], self.email)
        self.assertEqual(self.login(self.client).status_code, 401)
        self.assertEqual(self.login(self.client, email=new_email).status_code, 302)

    def test_signed_in_password_change_requires_current_password_and_csrf(self):
        self.assertEqual(self.login(self.client).status_code, 302)
        route = "/user/reset-password"
        fields = {"password": self.new_password, "confirm_password": self.new_password}
        self.assertEqual(self.client.post(route, data=fields).status_code, 400)
        self.assertEqual(self.post_form(
            self.client, route, current_password="wrong", **fields,
        ).status_code, 400)
        self.assertEqual(self.post_form(
            self.client, route, current_password=self.password, **fields,
        ).status_code, 302)
        self.assertEqual(self.login(self.client).status_code, 401)
        self.assertEqual(self.login(self.client, password=self.new_password).status_code, 302)

    def test_password_recovery_rejects_expired_and_used_links(self):
        signed_in_browser = app.test_client()
        self.assertEqual(self.login(signed_in_browser).status_code, 302)
        route = "/forgot-password"
        unknown = self.post_form(self.client, route, email="unknown@example.com")
        known = self.post_form(self.client, route, email=self.email)
        self.assertEqual((unknown.status_code, unknown.location), (known.status_code, known.location))
        expired_mail, = self.delivered_mail()
        with app.app_context(), get_db() as db:
            db.execute("UPDATE account_mail SET expires_at = 0")
        self.assertEqual(self.client.get(self.link(expired_mail)).status_code, 404)

        self.assertEqual(self.post_form(self.client, route, email=self.email).status_code, 302)
        recovery, = self.delivered_mail()
        link = self.link(recovery)
        self.assertEqual(self.client.get(link + "x").status_code, 404)
        self.assertEqual(self.post_form(
            self.client, link, password=self.new_password, confirm_password="different text",
        ).status_code, 400)
        self.assertEqual(self.post_form(
            self.client, link, password=self.new_password, confirm_password=self.new_password,
        ).status_code, 302)
        self.assertEqual(self.client.get(link).status_code, 404)
        self.assertEqual(signed_in_browser.get("/user").location, "/login")
        self.assertEqual(self.login(self.client).status_code, 401)
        self.assertEqual(self.login(self.client, password=self.new_password).status_code, 302)
