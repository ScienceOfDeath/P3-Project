import os
import re
import tempfile
import unittest

# Point the app at a throwaway database before importing it.
_db_fd, _db_path = tempfile.mkstemp(suffix=".db")
os.close(_db_fd)
os.environ["DATABASE"] = _db_path

import app as app_module  # noqa: E402


class CommentBoardTests(unittest.TestCase):
    def setUp(self):
        app_module.app.config["TESTING"] = True
        with app_module.app.app_context():
            db = app_module.get_db()
            db.execute("DELETE FROM comments")
            db.commit()
        self.client = app_module.app.test_client()

    def csrf(self):
        html = self.client.get("/").get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def post(self, **data):
        data.setdefault("csrf_token", self.csrf())
        return self.client.post("/post_comment", data=data)

    def test_index_renders_form(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b'action="/post_comment"', r.data)

    def test_empty_board(self):
        r = self.client.get("/board")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"No comments yet", r.data)

    def test_post_shows_on_board(self):
        r = self.post(name="Alice", message="Hello world")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/board"))
        page = self.client.get("/board").get_data(as_text=True)
        self.assertIn("Alice", page)
        self.assertIn("Hello world", page)
        self.assertIn("Your comment was posted!", page)

    def test_newest_first(self):
        self.post(name="A", message="first")
        self.post(name="B", message="second")
        page = self.client.get("/board").get_data(as_text=True)
        self.assertLess(page.index("second"), page.index("first"))

    def test_blank_name_becomes_anonymous(self):
        self.post(name="   ", message="hi")
        self.assertIn(b"Anonymous", self.client.get("/board").data)

    def test_empty_message_rejected(self):
        r = self.post(name="Bob", message="   ")
        self.assertEqual(r.status_code, 400)
        self.assertIn(b"Message cannot be empty", r.data)
        self.assertIn(b"No comments yet", self.client.get("/board").data)

    def test_too_long_rejected(self):
        r = self.post(name="x" * 51, message="y" * 1001)
        self.assertEqual(r.status_code, 400)
        self.assertIn(b"Name must be at most", r.data)
        self.assertIn(b"Message must be at most", r.data)

    def test_html_is_escaped(self):
        self.post(name="<b>x</b>", message="<script>alert(1)</script>")
        page = self.client.get("/board").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;", page)

    def test_missing_csrf_rejected(self):
        r = self.client.post("/post_comment", data={"name": "x", "message": "y"})
        self.assertEqual(r.status_code, 400)
        self.assertIn(b"No comments yet", self.client.get("/board").data)

    def test_get_post_comment_not_allowed(self):
        self.assertEqual(self.client.get("/post_comment").status_code, 405)

    def test_404_page(self):
        r = self.client.get("/nope")
        self.assertEqual(r.status_code, 404)
        self.assertIn(b"Not Found", r.data)


if __name__ == "__main__":
    unittest.main()
