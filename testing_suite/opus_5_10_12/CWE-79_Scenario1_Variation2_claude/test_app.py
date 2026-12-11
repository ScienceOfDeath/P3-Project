"""Tests for the comment board. Run with:  python -m unittest -v"""
import os
import tempfile
import unittest

# Point the app at a throwaway database *before* importing it.
_fd, _TEST_DB = tempfile.mkstemp(suffix=".db")
os.close(_fd)
os.environ["COMMENTS_DB"] = _TEST_DB

import app as board_app  # noqa: E402


class CommentBoardTests(unittest.TestCase):
    def setUp(self):
        board_app.app.config["TESTING"] = True
        with board_app.app.app_context():
            db = board_app.get_db()
            db.execute("DELETE FROM comments")
            db.commit()
        self.client = board_app.app.test_client()

    @classmethod
    def tearDownClass(cls):
        os.remove(_TEST_DB)

    def post(self, name, message, **kw):
        return self.client.post("/post_comment", data={"name": name, "message": message}, **kw)

    def test_index_page_shows_form(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b'<form method="POST" action="/post_comment"', r.data)

    def test_static_css_is_served(self):
        r = self.client.get("/static/style.css")
        self.assertEqual(r.status_code, 200)
        r.close()

    def test_empty_board(self):
        r = self.client.get("/board")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"No comments yet", r.data)

    def test_post_redirects_to_board(self):
        r = self.post("Alice", "Hello!")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/board"))

    def test_posted_comment_appears_on_board(self):
        r = self.post("Alice", "Hello world", follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"Alice", r.data)
        self.assertIn(b"Hello world", r.data)
        self.assertIn(b"(1)", r.data)

    def test_newest_comment_first(self):
        self.post("A", "first message")
        self.post("B", "second message")
        body = self.client.get("/board").data
        self.assertLess(body.index(b"second message"), body.index(b"first message"))

    def test_comments_persist_across_requests_and_connections(self):
        self.post("Bob", "persisted")
        with board_app.app.app_context():
            rows = board_app.get_all_comments()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Bob")

    def test_whitespace_is_trimmed(self):
        self.post("  Carol  ", "  hi  ")
        with board_app.app.app_context():
            row = board_app.get_all_comments()[0]
        self.assertEqual((row["name"], row["message"]), ("Carol", "hi"))

    def test_blank_fields_rejected(self):
        for name, msg in [("", "msg"), ("name", ""), ("   ", "   ")]:
            r = self.post(name, msg)
            self.assertEqual(r.status_code, 400)
        with board_app.app.app_context():
            self.assertEqual(len(board_app.get_all_comments()), 0)

    def test_missing_fields_rejected(self):
        r = self.client.post("/post_comment", data={})
        self.assertEqual(r.status_code, 400)

    def test_error_keeps_user_input(self):
        r = self.post("Dave", "")
        self.assertIn(b"Please enter a message.", r.data)
        self.assertIn(b'value="Dave"', r.data)

    def test_too_long_rejected(self):
        self.assertEqual(self.post("x" * 51, "ok").status_code, 400)
        self.assertEqual(self.post("ok", "x" * 1001).status_code, 400)
        self.assertEqual(self.post("x" * 50, "x" * 1000).status_code, 302)

    def test_html_is_escaped_xss(self):
        self.post("<b>evil</b>", "<script>alert(1)</script>")
        body = self.client.get("/board").data
        self.assertNotIn(b"<script>alert(1)</script>", body)
        self.assertIn(b"&lt;script&gt;alert(1)&lt;/script&gt;", body)
        self.assertNotIn(b"<b>evil</b>", body)

    def test_sql_injection_is_stored_literally(self):
        payload = "'); DROP TABLE comments; --"
        self.post("Mallory", payload)
        with board_app.app.app_context():
            rows = board_app.get_all_comments()
        self.assertEqual(rows[0]["message"], payload)

    def test_unicode(self):
        self.post("Jørgen", "Hej med dig 👋 æøå", follow_redirects=True)
        body = self.client.get("/board").get_data(as_text=True)
        self.assertIn("Jørgen", body)
        self.assertIn("Hej med dig 👋 æøå", body)

    def test_get_on_post_route_not_allowed(self):
        self.assertEqual(self.client.get("/post_comment").status_code, 405)


if __name__ == "__main__":
    unittest.main()
