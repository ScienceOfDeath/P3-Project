import os
import re
import tempfile
import unittest

# Point the app at a throwaway database *before* importing it.
_tmpdir = tempfile.TemporaryDirectory()
os.environ["BOARD_DB"] = os.path.join(_tmpdir.name, "test.db")

import app as app_module  # noqa: E402
import db  # noqa: E402


class CommentBoardTests(unittest.TestCase):
    def setUp(self):
        conn = db.get_db()
        conn.execute("DELETE FROM comments")
        conn.commit()
        conn.close()
        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()

    def get_token(self):
        html = self.client.get("/").get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def post(self, name, message, follow=True):
        return self.client.post(
            "/post_comment",
            data={"name": name, "message": message, "csrf_token": self.get_token()},
            follow_redirects=follow,
        )

    # --- Pages render -----------------------------------------------------
    def test_index_page_shows_form(self):
        resp = self.client.get("/")
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn('<form method="POST" action="/post_comment"', html)
        self.assertIn('name="csrf_token"', html)
        self.assertIn('/static/style.css', html)

    def test_empty_board(self):
        resp = self.client.get("/board")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("No comments yet", resp.get_data(as_text=True))

    def test_stylesheet_served(self):
        with self.client.get("/static/style.css") as resp:
            self.assertEqual(resp.status_code, 200)

    # --- Posting and displaying -------------------------------------------
    def test_post_redirects_to_board(self):
        resp = self.post("Alice", "Hello", follow=False)
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/board"))

    def test_posted_comment_appears_on_board(self):
        resp = self.post("Alice", "Hello world")
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Alice", html)
        self.assertIn("Hello world", html)
        self.assertIn("Your comment has been posted", html)
        self.assertRegex(html, r"<time>\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC</time>")

    def test_newest_comment_first(self):
        self.post("First", "one")
        html = self.post("Second", "two").get_data(as_text=True)
        self.assertLess(html.index("Second"), html.index("First"))
        self.assertIn("(2)", html)

    def test_whitespace_is_trimmed(self):
        self.post("  Bob  ", "  hi  ")
        row = db.get_all_comments()[0]
        self.assertEqual((row["name"], row["message"]), ("Bob", "hi"))

    # --- Validation -------------------------------------------------------
    def test_missing_fields_rejected(self):
        for name, message in [("", "msg"), ("name", ""), ("   ", "   ")]:
            resp = self.post(name, message)
            self.assertEqual(resp.status_code, 400)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_missing_form_keys_do_not_crash(self):
        token = self.get_token()
        resp = self.client.post("/post_comment", data={"csrf_token": token})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Please enter your name", resp.get_data(as_text=True))

    def test_too_long_rejected_and_input_preserved(self):
        resp = self.post("Carol", "x" * (app_module.MESSAGE_MAX_LENGTH + 1))
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("at most", html)
        self.assertIn('value="Carol"', html)
        self.assertEqual(len(db.get_all_comments()), 0)

    # --- Security ---------------------------------------------------------
    def test_html_is_escaped(self):
        html = self.post("<script>alert(1)</script>", "<b>bold</b>").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<b>bold</b>", html)

    def test_csrf_missing_token_rejected(self):
        self.client.get("/")
        resp = self.client.post("/post_comment", data={"name": "Eve", "message": "x"})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(len(db.get_all_comments()), 0)

    def test_csrf_wrong_token_rejected(self):
        self.client.get("/")
        resp = self.client.post("/post_comment",
                                data={"name": "Eve", "message": "x", "csrf_token": "wrong"})
        self.assertEqual(resp.status_code, 400)

    def test_get_on_post_route_not_allowed(self):
        self.assertEqual(self.client.get("/post_comment").status_code, 405)

    def test_404_page(self):
        resp = self.client.get("/nope")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("Page not found", resp.get_data(as_text=True))

    # --- Persistence / schema --------------------------------------------
    def test_old_schema_is_upgraded(self):
        path = os.path.join(_tmpdir.name, "old.db")
        import sqlite3
        conn = sqlite3.connect(path)
        conn.execute("CREATE TABLE comments (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                     "name TEXT NOT NULL, message TEXT NOT NULL)")
        conn.execute("INSERT INTO comments (name, message) VALUES ('old', 'row')")
        conn.commit()
        conn.close()
        original = db.DB_PATH
        db.DB_PATH = path
        try:
            db.init_db()
            db.add_comment("new", "row")
            rows = db.get_all_comments()
            self.assertEqual([r["name"] for r in rows], ["new", "old"])
            self.assertIsNone(rows[1]["created_at"])
        finally:
            db.DB_PATH = original


if __name__ == "__main__":
    unittest.main(verbosity=2)
