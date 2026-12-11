import os
import tempfile
import unittest

# Point the app at a throwaway database *before* importing it.
_tmpdir = tempfile.TemporaryDirectory()
os.environ["BOARD_DB"] = os.path.join(_tmpdir.name, "test.db")

import db  # noqa: E402
from app import app, MAX_NAME_LENGTH, MAX_MESSAGE_LENGTH  # noqa: E402


class MessageBoardTests(unittest.TestCase):
    def setUp(self):
        with db.get_connection() as conn:
            conn.execute("DELETE FROM comments")
        conn.close()
        self.client = app.test_client()

    def test_pages_render(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/board").status_code, 200)

    def test_empty_board(self):
        self.assertEqual(self.client.get("/api/comments").get_json(), [])

    def test_post_then_display(self):
        resp = self.client.post("/post_comment", data={"name": " Alice ", "message": "Hello!\nLine 2"})
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/board"))

        comments = self.client.get("/api/comments").get_json()
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["name"], "Alice")  # whitespace trimmed
        self.assertEqual(comments[0]["message"], "Hello!\nLine 2")
        self.assertIn("created_at", comments[0])

    def test_newest_first(self):
        self.client.post("/post_comment", data={"name": "A", "message": "first"})
        self.client.post("/post_comment", data={"name": "B", "message": "second"})
        messages = [c["message"] for c in self.client.get("/api/comments").get_json()]
        self.assertEqual(messages, ["second", "first"])

    def test_rejects_missing_or_blank_fields(self):
        for data in ({}, {"name": "A"}, {"message": "m"}, {"name": "   ", "message": "m"}):
            resp = self.client.post("/post_comment", data=data)
            self.assertEqual(resp.status_code, 400, data)
        self.assertEqual(self.client.get("/api/comments").get_json(), [])

    def test_rejects_too_long_fields(self):
        resp = self.client.post("/post_comment", data={"name": "x" * (MAX_NAME_LENGTH + 1), "message": "m"})
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/post_comment", data={"name": "A", "message": "x" * (MAX_MESSAGE_LENGTH + 1)})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.client.get("/api/comments").get_json(), [])

    def test_validation_error_keeps_input_and_escapes_it(self):
        resp = self.client.post("/post_comment", data={"name": "<b>Eve</b>", "message": ""})
        self.assertEqual(resp.status_code, 400)
        body = resp.get_data(as_text=True)
        self.assertIn("Message is required.", body)
        self.assertIn("&lt;b&gt;Eve&lt;/b&gt;", body)
        self.assertNotIn("<b>Eve</b>", body)

    def test_sql_injection_is_stored_as_plain_text(self):
        payload = "'); DROP TABLE comments; --"
        self.client.post("/post_comment", data={"name": "Mallory", "message": payload})
        comments = self.client.get("/api/comments").get_json()
        self.assertEqual(comments[0]["message"], payload)

    def test_oversized_request_rejected(self):
        resp = self.client.post("/post_comment", data={"name": "A", "message": "x" * 20000})
        self.assertEqual(resp.status_code, 413)


if __name__ == "__main__":
    unittest.main()
