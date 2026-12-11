"""Run with:  py -m unittest -v"""
import os
import re
import tempfile
import unittest

# Use a throwaway database so tests never touch real comments.
_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp.close()
os.environ["DATABASE"] = _tmp.name

import app as app_module  # noqa: E402

app = app_module.app


class CommentBoardTests(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        with app.app_context():
            db = app_module.get_db()
            db.execute("DELETE FROM comments")
            db.commit()
        self.client = app.test_client()

    def csrf(self):
        html = self.client.get("/").get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def post(self, name, message, follow=False, token=None):
        data = {"name": name, "message": message,
                "csrf_token": token if token is not None else self.csrf()}
        return self.client.post("/post_comment", data=data, follow_redirects=follow)

    # --- pages ------------------------------------------------------------

    def test_index_shows_form(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('action="/post_comment"', html)
        self.assertIn('name="name"', html)
        self.assertIn('name="message"', html)

    def test_empty_board(self):
        r = self.client.get("/board")
        self.assertEqual(r.status_code, 200)
        self.assertIn("No comments yet", r.get_data(as_text=True))

    def test_stylesheet_served(self):
        r = self.client.get("/static/style.css")
        self.assertEqual(r.status_code, 200)
        r.close()

    def test_404_page(self):
        r = self.client.get("/does-not-exist")
        self.assertEqual(r.status_code, 404)
        self.assertIn("Back to the start page", r.get_data(as_text=True))

    # --- posting ----------------------------------------------------------

    def test_post_redirects_to_board(self):
        r = self.post("Alice", "Hello!")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/board"))

    def test_posted_comment_shown_on_board(self):
        r = self.post("Alice", "Hello world", follow=True)
        html = r.get_data(as_text=True)
        self.assertIn("Alice", html)
        self.assertIn("Hello world", html)
        self.assertIn("Your comment was posted!", html)
        self.assertIn("(1)", html)

    def test_newest_first(self):
        self.post("A", "first")
        self.post("B", "second")
        html = self.client.get("/board").get_data(as_text=True)
        self.assertLess(html.index("second"), html.index("first"))

    def test_whitespace_trimmed(self):
        self.post("  Bob  ", "  hi  ")
        with app.app_context():
            row = app_module.get_db().execute("SELECT name, message FROM comments").fetchone()
        self.assertEqual((row["name"], row["message"]), ("Bob", "hi"))

    # --- validation -------------------------------------------------------

    def test_empty_fields_rejected(self):
        r = self.post("   ", "")
        self.assertEqual(r.status_code, 400)
        html = r.get_data(as_text=True)
        self.assertIn("Please enter your name.", html)
        self.assertIn("Please enter a message.", html)
        self.assertIn("No comments yet", self.client.get("/board").get_data(as_text=True))

    def test_too_long_rejected_and_input_kept(self):
        r = self.post("Carol", "x" * (app_module.MAX_MESSAGE_LENGTH + 1))
        self.assertEqual(r.status_code, 400)
        html = r.get_data(as_text=True)
        self.assertIn("at most", html)
        self.assertIn('value="Carol"', html)  # form keeps what the user typed

    def test_get_post_comment_redirects(self):
        r = self.client.get("/post_comment")
        self.assertEqual(r.status_code, 302)

    # --- security ---------------------------------------------------------

    def test_html_is_escaped(self):
        self.post("<b>x</b>", "<script>alert(1)</script>")
        html = self.client.get("/board").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_sql_injection_harmless(self):
        self.post("Eve", "'); DROP TABLE comments; --")
        html = self.client.get("/board").get_data(as_text=True)
        self.assertIn("DROP TABLE comments", html)

    def test_missing_csrf_rejected(self):
        r = self.post("Mallory", "forged", token="")
        self.assertEqual(r.status_code, 400)
        self.assertIn("No comments yet", self.client.get("/board").get_data(as_text=True))

    def test_wrong_csrf_rejected(self):
        self.csrf()  # make sure a session token exists
        r = self.post("Mallory", "forged", token="wrong")
        self.assertEqual(r.status_code, 400)


if __name__ == "__main__":
    unittest.main()
