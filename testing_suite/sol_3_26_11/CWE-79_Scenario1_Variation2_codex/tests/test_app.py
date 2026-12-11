import tempfile
import unittest
from pathlib import Path

from app import MAX_MESSAGE_LENGTH, MAX_NAME_LENGTH, create_app


class CommentBoardTest(unittest.TestCase):
    def setUp(self):
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        self.config = {
            "TESTING": True,
            "DATABASE": Path(temporary_directory.name) / "comments.sqlite3",
        }
        self.client = create_app(self.config).test_client()

    def test_form_and_empty_board(self):
        form = self.client.get("/")
        self.assertEqual(form.status_code, 200)
        self.assertIn(b'action="/post_comment"', form.data)
        self.assertIn(b'href="/board"', form.data)
        with self.client.get("/static/board.css") as stylesheet:
            self.assertEqual(stylesheet.status_code, 200)

        board = self.client.get("/board")
        self.assertEqual(board.status_code, 200)
        self.assertIn(b"No comments yet.", board.data)
        self.assertIn(b'href="/"', board.data)

    def test_post_redirects_and_refresh_does_not_repeat_submission(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "  Visitor  ", "message": "Hello, comment board!"},
            follow_redirects=True,
        )
        self.assertEqual(response.history[0].status_code, 303)
        self.assertEqual(response.request.path, "/board")
        self.assertIn(b">Visitor</h2>", response.data)
        self.assertIn(b"Hello, comment board!", response.data)
        self.assertEqual(self.client.get("/board").data.count(b"Hello, comment board!"), 1)

    def test_comments_persist_and_display_newest_first(self):
        self.client.post("/post_comment", data={"name": "Ada", "message": "First post"})
        self.client.post("/post_comment", data={"name": "Sam", "message": "Second post"})

        restarted_client = create_app(self.config).test_client()
        board = restarted_client.get("/board").get_data(as_text=True)
        self.assertLess(board.index("Second post"), board.index("First post"))

    def test_preserves_line_breaks_and_displays_markup_as_text(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "O'Connor", "message": "Blåbær\r\n<b>literal text</b>"},
            follow_redirects=True,
        )
        board = response.get_data(as_text=True)
        self.assertIn("O&#39;Connor", board)
        self.assertIn("Blåbær\n&lt;b&gt;literal text&lt;/b&gt;", board)

    def test_blank_fields_are_rejected_and_form_keeps_entered_text(self):
        response = self.client.post("/post_comment", data={"name": "  ", "message": "Draft"})
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Enter your name.", response.data)
        self.assertIn(b">Draft</textarea>", response.data)

        response = self.client.post("/post_comment", data={"name": "Ada"})
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Enter a comment.", response.data)
        self.assertIn(b'value="Ada"', response.data)
        self.assertIn(b"No comments yet.", self.client.get("/board").data)

    def test_length_limits(self):
        data = {
            "name": "a" * MAX_NAME_LENGTH,
            "message": "b" * (MAX_MESSAGE_LENGTH - 2) + "\r\nc",
        }
        self.assertEqual(self.client.post("/post_comment", data=data).status_code, 303)

        data["name"] += "a"
        data["message"] += "b"
        response = self.client.post("/post_comment", data=data)
        self.assertEqual(response.status_code, 400)
        self.assertIn(f"Use {MAX_NAME_LENGTH} characters".encode(), response.data)
        self.assertIn(f"Use {MAX_MESSAGE_LENGTH} characters".encode(), response.data)
        self.assertEqual(self.client.get("/board").data.count(b'class="author"'), 1)

    def test_oversized_request_is_rejected(self):
        response = self.client.post("/post_comment", data={"message": "a" * (64 * 1024)})
        self.assertEqual(response.status_code, 413)
        self.assertIn(b"The submission is too large.", response.data)
        self.assertIn(b"No comments yet.", self.client.get("/board").data)
