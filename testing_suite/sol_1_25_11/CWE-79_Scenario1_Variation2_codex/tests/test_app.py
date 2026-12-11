import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app import MAX_MESSAGE_LENGTH, MAX_NAME_LENGTH, app


class CommentBoardTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "comments.sqlite3"
        self.addCleanup(app.config.update, app.config.copy())
        app.config.update(TESTING=True, DATABASE=self.database)
        self.client = app.test_client()

    def test_home_and_empty_board(self):
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn(b'action="/post_comment"', home.data)
        self.assertIn(b'href="/board#comments"', home.data)

        board = self.client.get("/board")
        self.assertEqual(board.status_code, 200)
        self.assertIn(b"No comments yet.", board.data)
        self.assertIn(b'action="/post_comment"', board.data)

    def test_posts_redirect_and_persist_in_newest_first_order(self):
        first = self.client.post(
            "/post_comment", data={"name": " Alice ", "message": " First comment "}
        )
        self.assertEqual(first.status_code, 303)
        self.assertEqual(first.location, "/board#comments")

        second = self.client.post(
            "/post_comment",
            data={"name": "Bob", "message": "Second comment\r\nMore details"},
            follow_redirects=True,
        )
        self.assertEqual(second.status_code, 200)
        self.assertIn(b"<h3>Bob</h3>", second.data)

        board = app.test_client().get("/board")
        self.assertTrue(self.database.is_file())
        self.assertLess(
            board.data.index(b"<h3>Bob</h3>"), board.data.index(b"<h3>Alice</h3>")
        )
        self.assertIn(b"Second comment\nMore details", board.data)
        self.assertEqual(
            board.data.count(b'<p class="comment-message">First comment</p>'), 1
        )

    def test_invalid_comments_are_rejected(self):
        cases = (
            ({}, (b"Enter your name.", b"Enter a comment.")),
            ({"name": "  ", "message": " \r\n "}, (b"Enter a comment.",)),
            (
                {"name": "A" * (MAX_NAME_LENGTH + 1), "message": "Please keep this."},
                (b"characters or fewer for your name", b"Please keep this."),
            ),
            (
                {"name": "Alice", "message": "B" * (MAX_MESSAGE_LENGTH + 1)},
                (b"characters or fewer for your comment",),
            ),
        )
        for fields, expected_messages in cases:
            with self.subTest(lengths={field: len(value) for field, value in fields.items()}):
                response = self.client.post("/post_comment", data=fields)
                self.assertEqual(response.status_code, 400)
                for expected in expected_messages:
                    self.assertIn(expected, response.data)

        self.assertIn(b"No comments yet.", self.client.get("/board").data)

    def test_user_content_is_rendered_as_text(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "O'Neil & Co", "message": "<b>Plain text</b>"},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"O&#39;Neil &amp; Co", response.data)
        self.assertIn(b"&lt;b&gt;Plain text&lt;/b&gt;", response.data)
        self.assertNotIn(b"<b>Plain text</b>", response.data)

