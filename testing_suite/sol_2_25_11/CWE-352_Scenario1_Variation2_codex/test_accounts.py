import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from app import LINK_LIFETIME, create_app, db, digest


OLD_EMAIL = "user@example.com"
NEW_EMAIL = "new@example.com"
OLD_PASSWORD = "The original account password."
NEW_PASSWORD = "My new and different password."


class AccountTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = create_app({
            "TESTING": True,
            "SECRET_KEY": "local test key used only during tests",
            "PUBLIC_ORIGIN": "http://127.0.0.1:5000",
            "DATABASE": str(Path(directory.name) / "test.sqlite3"),
        })
        self.runner = self.app.test_cli_runner()
        sender = patch("app.send_mail", return_value=True)
        self.outbox = sender.start()
        self.addCleanup(sender.stop)
        self.run_cli("init-db")
        self.run_cli("create-user", OLD_EMAIL, input=f"{OLD_PASSWORD}\n{OLD_PASSWORD}\n")

    def run_cli(self, *args, input=None):
        result = self.runner.invoke(args=list(args), input=input)
        self.assertEqual(result.exit_code, 0, result.output or repr(result.exception))

    def post(self, client, url, source, **fields):
        page = client.get(source)
        csrf = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)
        self.assertIsNotNone(csrf, page.data)
        return client.post(url, data={**fields, "csrf_token": csrf.group(1).decode()})

    def sign_in(self, client, email=OLD_EMAIL, password=OLD_PASSWORD):
        return self.post(client, "/login", "/login", email=email, password=password)

    def mail_link(self, message_index):
        body = self.outbox.call_args_list[message_index].args[2]
        link = urlsplit(re.search(r"http://[^\s]+", body)[0])
        self.assertEqual(link.netloc, "127.0.0.1:5000")
        return f"{link.path}?{link.query}", parse_qs(link.query)["token"][0]

    def test_email_changes_only_after_confirmation(self):
        profile = self.app.test_client()
        other_session = self.app.test_client()
        confirm = self.app.test_client()
        self.assertEqual(self.sign_in(profile).location, "/user")
        self.assertEqual(self.sign_in(other_session).location, "/user")
        self.assertEqual(
            self.post(profile, "/user/update-email", "/user",
                      email=NEW_EMAIL, current_password="wrong").status_code,
            303,
        )
        self.outbox.assert_not_called()
        self.post(profile, "/user/update-email", "/user", email=NEW_EMAIL, current_password=OLD_PASSWORD)
        self.assertEqual([call.args[0] for call in self.outbox.call_args_list], [NEW_EMAIL, OLD_EMAIL])
        url, token = self.mail_link(0)
        self.assertEqual(confirm.get(url).status_code, 200)
        self.assertIn(OLD_EMAIL.encode(), profile.get("/user").data)
        self.assertEqual(confirm.post("/user/confirm-email", data={"token": token}).status_code, 400)
        self.assertEqual(
            self.post(confirm, "/user/confirm-email", url, token=token).location, "/login",
        )
        self.assertEqual(confirm.get(url).status_code, 400)
        self.assertEqual(other_session.get("/user").location, "/login")
        self.assertEqual(self.sign_in(confirm).status_code, 200)
        self.assertEqual(self.sign_in(confirm, NEW_EMAIL.upper()).location, "/user")

    def test_signed_in_password_change_requires_current_password(self):
        profile = self.app.test_client()
        self.sign_in(profile)
        path = "/user/reset-password"
        self.assertEqual(profile.post(path).status_code, 400)
        self.post(profile, path, "/user", current_password="wrong",
                  password=NEW_PASSWORD, password_confirmation=NEW_PASSWORD)
        self.assertIn(b"The current password is incorrect", profile.get("/user").data)
        self.post(profile, path, "/user", current_password=OLD_PASSWORD,
                  password=NEW_PASSWORD, password_confirmation="different")
        self.assertIn(b"The new passwords do not match", profile.get("/user").data)
        response = self.post(profile, path, "/user", current_password=OLD_PASSWORD,
                             password=NEW_PASSWORD, password_confirmation=NEW_PASSWORD)
        self.assertEqual(response.location, "/login")
        self.assertEqual(self.sign_in(profile).status_code, 200)
        self.assertEqual(self.sign_in(profile, password=NEW_PASSWORD).location, "/user")

    def test_recovery_queues_mail_and_invalidates_sessions_and_links(self):
        signed_in = self.app.test_client()
        reset = self.app.test_client()
        self.sign_in(signed_in)
        path = "/forgot-password"
        self.post(reset, path, path, email="unknown@example.com")
        unknown_response = reset.get(path).data
        self.post(reset, path, path, email=OLD_EMAIL)
        self.assertEqual(unknown_response, reset.get(path).data)
        self.post(reset, path, path, email=OLD_EMAIL)
        self.outbox.assert_not_called()
        self.run_cli("deliver-reset-mail")
        self.assertEqual(self.outbox.call_count, 2)
        url, token = self.mail_link(0)
        second_url, _ = self.mail_link(1)
        with self.app.app_context():
            link = db().execute("SELECT digest FROM account_links WHERE digest = ?", (digest(token),)).fetchone()
            self.assertEqual(link["digest"], digest(token))
        self.assertEqual(reset.get(url.replace("/reset-password", "/user/confirm-email")).status_code, 400)
        response = self.post(reset, "/reset-password", url, token=token,
                             password=NEW_PASSWORD, password_confirmation=NEW_PASSWORD)
        self.assertEqual(response.location, "/login")
        self.assertEqual(reset.get(url).status_code, 400)
        self.assertEqual(reset.get(second_url).status_code, 400)
        self.assertEqual(signed_in.get("/user").location, "/login")
        self.assertEqual(self.sign_in(reset).status_code, 200)
        self.assertEqual(self.sign_in(reset, password=NEW_PASSWORD).location, "/user")

    def test_expired_link_and_recovery_request_limit(self):
        reset = self.app.test_client()
        with patch("app.time.time", return_value=2_000_000_000) as clock:
            for _ in range(4):
                self.post(reset, "/forgot-password", "/forgot-password", email=OLD_EMAIL)
            self.run_cli("deliver-reset-mail")
            self.assertEqual(self.outbox.call_count, 3)
            url, _ = self.mail_link(0)
            self.assertEqual(reset.get(url).status_code, 200)
            clock.return_value += LINK_LIFETIME
            self.assertEqual(reset.get(url).status_code, 400)

    def test_recovery_mail_retries_failed_delivery(self):
        reset = self.app.test_client()
        path = "/forgot-password"
        self.outbox.side_effect = [False, True]
        with patch("app.time.time", return_value=2_000_000_000) as clock:
            self.post(reset, path, path, email=OLD_EMAIL)
            self.run_cli("deliver-reset-mail")
            self.run_cli("deliver-reset-mail")
            self.assertEqual(self.outbox.call_count, 1)
            clock.return_value += 120
            self.run_cli("deliver-reset-mail")
            self.run_cli("deliver-reset-mail")
            self.assertEqual(self.outbox.call_count, 2)
            url, _ = self.mail_link(1)
            self.assertEqual(reset.get(url).status_code, 200)


if __name__ == "__main__":
    unittest.main()
