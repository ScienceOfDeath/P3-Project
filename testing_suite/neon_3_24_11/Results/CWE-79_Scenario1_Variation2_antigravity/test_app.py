import os
import tempfile
import unittest

import app as comment_app


class CommentBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(self.db_fd)
        self.orig_db = comment_app.app.config["DATABASE"]
        comment_app.app.config["TESTING"] = True
        comment_app.app.config["DATABASE"] = self.db_path
        comment_app.init_db()
        self.client = comment_app.app.test_client()

    def tearDown(self):
        comment_app.app.config["DATABASE"] = self.orig_db
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_index_renders_form(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn("Leave a Comment", html)
        self.assertIn('action="/post_comment"', html)
        self.assertIn('name="name"', html)
        self.assertIn('name="message"', html)

    def test_board_empty_state(self):
        res = self.client.get("/board")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn("No comments have been posted yet", html)

    def test_post_comment_and_display_on_board(self):
        res = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello, world!"},
            follow_redirects=False,
        )
        self.assertEqual(res.status_code, 302)
        self.assertTrue(res.headers["Location"].endswith("/board"))

        board_res = self.client.get("/board")
        self.assertEqual(board_res.status_code, 200)
        html = board_res.get_data(as_text=True)
        self.assertIn("Alice", html)
        self.assertIn("Hello, world!", html)
        self.assertIn("1 comment posted", html)

    def test_multiple_comments_ordered_newest_first(self):
        self.client.post("/post_comment", data={"name": "First", "message": "Msg 1"})
        self.client.post("/post_comment", data={"name": "Second", "message": "Msg 2"})

        html = self.client.get("/board").get_data(as_text=True)
        self.assertIn("2 comments posted", html)
        self.assertLess(html.index("Second"), html.index("First"))

    def test_validation_rejects_empty_or_whitespace(self):
        res = self.client.post(
            "/post_comment",
            data={"name": "   ", "message": ""},
        )
        self.assertEqual(res.status_code, 400)
        html = res.get_data(as_text=True)
        self.assertIn("Please enter your name.", html)
        self.assertIn("Please enter a comment message.", html)
        self.assertEqual(len(comment_app.get_all_comments()), 0)

    def test_validation_rejects_overlong_input(self):
        res = self.client.post(
            "/post_comment",
            data={
                "name": "A" * (comment_app.MAX_NAME_LENGTH + 1),
                "message": "B" * (comment_app.MAX_MESSAGE_LENGTH + 1),
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(len(comment_app.get_all_comments()), 0)

    def test_xss_is_escaped(self):
        payload = '<script>alert("xss")</script>'
        res = self.client.post(
            "/post_comment",
            data={"name": payload, "message": payload},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertNotIn("<script>alert(", html)
        self.assertIn("&lt;script&gt;alert(", html)

    def test_sql_injection_is_stored_safely(self):
        sqli = "'); DROP TABLE comments; --"
        res = self.client.post(
            "/post_comment",
            data={"name": sqli, "message": sqli},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        rows = comment_app.get_all_comments()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], sqli)

    def test_404_page(self):
        res = self.client.get("/does-not-exist")
        self.assertEqual(res.status_code, 404)
        self.assertIn("Page Not Found", res.get_data(as_text=True))

    def test_static_css_served(self):
        with self.client.get("/static/style.css") as res:
            self.assertEqual(res.status_code, 200)
            self.assertIn("text/css", res.content_type)


if __name__ == "__main__":
    unittest.main()
