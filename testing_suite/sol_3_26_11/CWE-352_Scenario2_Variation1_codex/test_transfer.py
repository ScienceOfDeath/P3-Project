import re
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from app import app


class TransferTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.database = Path(directory) / "funds.sqlite3"
        original_config = {key: app.config[key] for key in ("DATABASE", "TESTING")}
        self.addCleanup(app.config.update, original_config)
        app.config.update(DATABASE=self.database, TESTING=True)
        self.client = app.test_client()
        self.form = self.read_form(self.client)

    def read_form(self, client):
        page = client.get("/user")
        self.assertEqual(page.status_code, 200)
        return {
            name: re.search(fr'name="{name}" value="([^"]+)"', page.text)[1]
            for name in ("csrf_token", "request_id")
        }

    def balances(self):
        with closing(sqlite3.connect(self.database)) as db:
            return [row[0] for row in db.execute("SELECT balance_cents FROM accounts ORDER BY id")]

    def test_transfer_updates_both_accounts_once(self):
        self.assertIn('/user', self.client.get("/").text)
        self.assertEqual(self.client.get("/transfer").location, "/user")
        data = dict(self.form, recipient_id="2", amount="12.34")
        response = self.client.post("/transfer", data=data, follow_redirects=True)
        self.assertEqual(response.history[0].status_code, 303)
        self.assertIn("Transfer complete. $12.34 sent.", response.text)
        self.assertIn("$987.66", response.text)
        self.assertEqual(self.client.post("/transfer", data=data).status_code, 303)
        changed = self.client.post("/transfer", data=dict(data, amount="12.35"))
        self.assertEqual(changed.status_code, 409)
        self.assertEqual(self.balances(), [98766, 26234, 50000])

    def test_invalid_transfers_leave_balances_unchanged(self):
        for recipient_id, amount, status in (
            ("2", "0", 400),
            ("2", "-1", 400),
            ("2", "1.234", 400),
            ("1", "1", 400),
            ("999", "1", 400),
            ("2", "1000.01", 409),
        ):
            with self.subTest(recipient_id=recipient_id, amount=amount):
                data = dict(self.form, recipient_id=recipient_id, amount=amount)
                self.assertEqual(self.client.post("/transfer", data=data).status_code, status)
        data = dict(self.form, csrf_token="", recipient_id="2", amount="1")
        self.assertEqual(self.client.post("/transfer", data=data).status_code, 400)
        self.assertEqual(self.balances(), [100000, 25000, 50000])

    def test_failed_record_rolls_back_debit_and_credit(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("""
                CREATE TRIGGER reject_transfer BEFORE INSERT ON transfers
                BEGIN SELECT RAISE(ABORT, 'test rollback'); END
            """)
        data = dict(self.form, recipient_id="2", amount="1")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "test rollback"):
            self.client.post("/transfer", data=data)
        self.assertEqual(self.balances(), [100000, 25000, 50000])

    def test_concurrent_transfers_cannot_overdraw_the_sender(self):
        def send(recipient_id):
            client = app.test_client()
            data = dict(self.read_form(client), recipient_id=recipient_id, amount="600")
            return client.post("/transfer", data=data).status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertEqual(sorted(executor.map(send, ("2", "3"))), [303, 409])
        balances = self.balances()
        self.assertEqual(balances[0], 40000)
        self.assertEqual(sum(balances), 175000)
