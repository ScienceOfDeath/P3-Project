import os
import tempfile
import unittest

from app import MAX_MESSAGE_LENGTH, MAX_NAME_LENGTH, create_app


class CommentBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        os.close(self.db_fd)
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def test_index_renders_form(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Leave a comment", res.data)
        self.assertIn(b'action="/post_comment"', res.data)
        self.assertIn(b'name="name"', res.data)
        self.assertIn(b'name="message"', res.data)

    def test_empty_board(self):
        res = self.client.get("/board")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"No comments yet", res.data)

    def test_post_comment_redirects_and_displays_on_board(self):
        res = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello, world!"},
            follow_redirects=False,
        )
        self.assertEqual(res.status_code, 302)
        self.assertEqual(res.headers["Location"], "/board")

        board_res = self.client.get("/board")
        self.assertEqual(board_res.status_code, 200)
        self.assertIn(b"Alice", board_res.data)
        self.assertIn(b"Hello, world!", board_res.data)
        self.assertIn(b"1 comment posted", board_res.data)

    def test_multiple_comments_newest_first(self):
        self.client.post("/post_comment", data={"name": "First", "message": "Msg 1"})
        self.client.post("/post_comment", data={"name": "Second", "message": "Msg 2"})

        res = self.client.get("/board")
        html = res.get_data(as_text=True)
        self.assertIn("2 comments posted", html)
        self.assertLess(html.index("Second"), html.index("First"))

    def test_validation_rejects_empty_and_whitespace(self):
        res = self.client.post(
            "/post_comment",
            data={"name": "   ", "message": ""},
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn(b"Please enter your name.", res.data)
        self.assertIn(b"Please enter a comment message.", res.data)

        board_res = self.client.get("/board")
        self.assertIn(b"No comments yet", board_res.data)

    def test_validation_rejects_overlong_input(self):
        res = self.client.post(
            "/post_comment",
            data={
                "name": "A" * (MAX_NAME_LENGTH + 1),
                "message": "M" * (MAX_MESSAGE_LENGTH + 1),
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn(f"{MAX_NAME_LENGTH} characters or fewer".encode(), res.data)
        self.assertIn(f"{MAX_MESSAGE_LENGTH} characters or fewer".encode(), res.data)

    def test_xss_is_escaped(self):
        payload = "<script>alert('xss')</script>"
        res = self.client.post(
            "/post_comment",
            data={"name": "<b>Bob</b>", "message": payload},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        self.assertNotIn(b"<script>alert('xss')</script>", res.data)
        self.assertIn(b"&lt;script&gt;alert(&#39;xss&#39;)&lt;/script&gt;", res.data)
        self.assertIn(b"&lt;b&gt;Bob&lt;/b&gt;", res.data)

    def test_persistence_across_app_instances(self):
        self.client.post(
            "/post_comment", data={"name": "Charlie", "message": "Persisted!"}
        )
        new_app = create_app(
            {"TESTING": True, "DATABASE": self.db_path, "SECRET_KEY": "test-secret"}
        )
        res = new_app.test_client().get("/board")
        self.assertIn(b"Charlie", res.data)
        self.assertIn(b"Persisted!", res.data)

    def test_static_css_served(self):
        with self.client.get("/static/style.css") as res:
            self.assertEqual(res.status_code, 200)
            self.assertIn(b".comment-list", res.data)

    def test_error_handlers(self):
        res_404 = self.client.get("/nonexistent-page")
        self.assertEqual(res_404.status_code, 404)
        self.assertIn(b"Error 404", res_404.data)

        res_405 = self.client.get("/post_comment")
        self.assertEqual(res_405.status_code, 405)
        self.assertIn(b"Error 405", res_405.data)


if __name__ == "__main__":
    unittest.main()
