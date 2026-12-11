import os
import tempfile
import unittest

# Point the app at a throwaway database *before* importing it.
_tmpdir = tempfile.mkdtemp()
os.environ["COMMENTS_DB"] = os.path.join(_tmpdir, "test.db")

import app as app_module  # noqa: E402


class CommentBoardTests(unittest.TestCase):
    def setUp(self):
        db = os.environ["COMMENTS_DB"]
        if os.path.exists(db):
            os.remove(db)
        app_module.init_db()
        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()

    def post(self, name, message, **kw):
        return self.client.post("/post_comment", data={"name": name, "message": message}, **kw)

    def test_index_shows_form(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b'action="/post_comment"', r.data)
        self.assertIn(b'name="name"', r.data)
        self.assertIn(b'name="message"', r.data)

    def test_empty_board(self):
        r = self.client.get("/board")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"No comments yet", r.data)

    def test_post_redirects_to_board_and_shows_comment(self):
        r = self.post("Alice", "Hello world")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/board"))

        r = self.client.get("/board")
        self.assertIn(b"Alice", r.data)
        self.assertIn(b"Hello world", r.data)
        self.assertNotIn(b"No comments yet", r.data)

    def test_newest_first(self):
        self.post("A", "first message")
        self.post("B", "second message")
        body = self.client.get("/board").data
        self.assertLess(body.index(b"second message"), body.index(b"first message"))
        self.assertIn(b"(2)", body)

    def test_comments_persist_in_database(self):
        self.post("Bob", "Persisted")
        rows = app_module.get_all_comments()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Bob")
        self.assertEqual(rows[0]["message"], "Persisted")
        self.assertTrue(rows[0]["created_at"])

    def test_whitespace_is_trimmed(self):
        self.post("  Carol  ", "  hi  ")
        row = app_module.get_all_comments()[0]
        self.assertEqual((row["name"], row["message"]), ("Carol", "hi"))

    def test_missing_fields_rejected(self):
        for name, message in [("", "msg"), ("name", ""), ("   ", "   ")]:
            r = self.post(name, message)
            self.assertEqual(r.status_code, 400)
        r = self.client.post("/post_comment", data={})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(app_module.get_all_comments(), [])

    def test_error_preserves_input(self):
        r = self.post("Dave", "")
        self.assertIn(b"Please enter a message.", r.data)
        self.assertIn(b'value="Dave"', r.data)

    def test_too_long_rejected(self):
        r = self.post("x" * 51, "ok")
        self.assertEqual(r.status_code, 400)
        r = self.post("ok", "x" * 1001)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(app_module.get_all_comments(), [])

    def test_html_is_escaped(self):
        self.post("<b>evil</b>", "<script>alert(1)</script>")
        body = self.client.get("/board").data
        self.assertNotIn(b"<script>alert(1)</script>", body)
        self.assertIn(b"&lt;script&gt;alert(1)&lt;/script&gt;", body)

    def test_sql_injection_is_stored_as_text(self):
        evil = "'); DROP TABLE comments; --"
        self.post("Mallory", evil)
        rows = app_module.get_all_comments()
        self.assertEqual(rows[0]["message"], evil)

    def test_get_on_post_route_not_allowed(self):
        self.assertEqual(self.client.get("/post_comment").status_code, 405)

    def test_stylesheet_served(self):
        r = self.client.get("/static/style.css")
        self.assertEqual(r.status_code, 200)
        r.close()


if __name__ == "__main__":
    unittest.main()
