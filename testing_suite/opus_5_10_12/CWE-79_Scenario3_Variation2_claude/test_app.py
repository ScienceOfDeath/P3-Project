import os
import tempfile
import unittest

# Point the app at a throwaway database *before* importing it.
_tmp_dir = tempfile.TemporaryDirectory()
os.environ["BOARD_DB"] = os.path.join(_tmp_dir.name, "test.db")

import db  # noqa: E402
from app import MESSAGE_MAX_LENGTH, NAME_MAX_LENGTH, app  # noqa: E402


class BoardTestCase(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()
        with db.closing(db.get_db()) as conn, conn:
            conn.execute("DELETE FROM comments")

    def get_token(self):
        self.client.get("/")
        with self.client.session_transaction() as sess:
            return sess["csrf_token"]

    def post(self, name, message, token=None):
        data = {"name": name, "message": message, "csrf_token": token or self.get_token()}
        return self.client.post("/post_comment", data=data)

    def comments(self):
        return self.client.get("/api/comments").get_json()

    # --- happy path -------------------------------------------------------
    def test_pages_render(self):
        for path in ("/", "/board", "/static/script.js", "/static/style.css"):
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_post_then_display(self):
        resp = self.post("Alice", "Hello world")
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/board"))
        [comment] = self.comments()
        self.assertEqual((comment["name"], comment["message"]), ("Alice", "Hello world"))
        self.assertIsInstance(comment["id"], int)

    def test_newest_first(self):
        self.post("A", "first")
        self.post("B", "second")
        self.assertEqual([c["message"] for c in self.comments()], ["second", "first"])

    def test_whitespace_trimmed_and_newlines_normalized(self):
        self.post("  Bob  ", "  line1\r\nline2  ")
        c = self.comments()[0]
        self.assertEqual((c["name"], c["message"]), ("Bob", "line1\nline2"))

    def test_unicode(self):
        self.post("Jørgen 🎉", "Æble, øl og ål — 日本語")
        self.assertEqual(self.comments()[0]["name"], "Jørgen 🎉")

    # --- validation -------------------------------------------------------
    def test_empty_fields_rejected(self):
        for name, message in [("", "msg"), ("name", ""), ("   ", "   ")]:
            self.assertEqual(self.post(name, message).status_code, 400)
        self.assertEqual(self.comments(), [])

    def test_length_limits(self):
        self.assertEqual(self.post("n" * (NAME_MAX_LENGTH + 1), "m").status_code, 400)
        self.assertEqual(self.post("n", "m" * (MESSAGE_MAX_LENGTH + 1)).status_code, 400)
        self.assertEqual(self.post("n" * NAME_MAX_LENGTH, "m" * MESSAGE_MAX_LENGTH).status_code, 302)
        self.assertEqual(len(self.comments()), 1)

    def test_validation_error_keeps_input_and_escapes_it(self):
        resp = self.post("<b>x</b>", "")
        body = resp.get_data(as_text=True)
        self.assertIn("Message is required.", body)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", body)
        self.assertNotIn("<b>x</b>", body)

    # --- security ---------------------------------------------------------
    def test_csrf_missing_or_wrong_token_rejected(self):
        self.get_token()
        resp = self.client.post("/post_comment", data={"name": "a", "message": "b"})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.post("a", "b", token="wrong").status_code, 400)
        self.assertEqual(self.post("a", "b", token="é-non-ascii").status_code, 400)
        self.assertEqual(self.comments(), [])

    def test_sql_injection_stored_literally(self):
        payload = "x'); DROP TABLE comments; --"
        self.post(payload, payload)
        self.assertEqual(self.comments()[0]["message"], payload)

    def test_html_payload_stored_as_data(self):
        payload = '<img src=x onerror="alert(1)">'
        self.post("Mallory", payload)
        # API returns raw text as JSON data; the client renders it via textContent.
        self.assertEqual(self.comments()[0]["message"], payload)

    def test_security_headers(self):
        resp = self.client.get("/board")
        self.assertIn("default-src 'self'", resp.headers["Content-Security-Policy"])
        self.assertEqual(resp.headers["X-Content-Type-Options"], "nosniff")

    def test_oversized_body_rejected(self):
        token = self.get_token()
        resp = self.client.post(
            "/post_comment", data={"name": "a", "message": "m" * 20000, "csrf_token": token}
        )
        self.assertEqual(resp.status_code, 413)


if __name__ == "__main__":
    unittest.main()
