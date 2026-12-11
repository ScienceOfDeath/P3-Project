import tempfile
import unittest
from pathlib import Path

from app import MESSAGE_LIMIT, NAME_LIMIT, app


class BoardTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "comments.db"
        original_config = {key: app.config[key] for key in ("BOARD_DB", "TESTING")}
        self.addCleanup(app.config.update, original_config)
        app.config.update(BOARD_DB=self.database, TESTING=True)
        self.client = app.test_client()

    def test_form_and_empty_board(self):
        form = self.client.get("/")
        self.assertEqual(form.status_code, 200)
        self.assertIn(b'action="/post_comment"', form.data)
        self.assertFalse(self.database.exists())
        self.assertIn(b"No comments yet.", self.client.get("/board").data)
        self.assertEqual(self.client.get("/api/comments").json, [])
        self.assertTrue(self.database.is_file())

    def test_post_redirects_and_refresh_reads_persisted_comments(self):
        first = self.client.post("/post_comment", data={"name": "  Ada  ", "message": " First "})
        self.assertEqual(first.status_code, 303)
        self.assertEqual(first.location, "/board")

        second = self.client.post(
            "/post_comment", data={"name": "Lin", "message": "Second\r\nLine"}, follow_redirects=True
        )
        self.assertEqual(second.status_code, 200)
        self.assertLess(second.data.index(b"Second\nLine"), second.data.index(b"First"))

        reader = app.test_client()
        self.assertEqual(reader.get("/board").data, second.data)
        self.assertEqual(
            reader.get("/api/comments").json,
            [{"name": "Lin", "message": "Second\nLine"}, {"name": "Ada", "message": "First"}],
        )

    def test_invalid_comments_are_rejected_without_writing(self):
        blank = self.client.post("/post_comment", data={"name": " ", "message": "\t"})
        self.assertEqual(blank.status_code, 400)
        self.assertIn(b"Enter your name.", blank.data)
        self.assertIn(b"Enter a comment.", blank.data)
        oversized = self.client.post(
            "/post_comment", data={"name": "a" * (NAME_LIMIT + 1), "message": "x" * (MESSAGE_LIMIT + 1)}
        )
        self.assertEqual(oversized.status_code, 400)
        self.assertIn(b"Use 80 characters", oversized.data)
        self.assertIn(b"Use 2,000 characters", oversized.data)
        self.assertEqual(self.client.get("/api/comments").json, [])

    def test_exact_limits_accept_browser_line_endings(self):
        message = "a\r\n" * 999 + "ab"
        response = self.client.post("/post_comment", data={"name": "n" * NAME_LIMIT, "message": message})
        self.assertEqual(response.status_code, 303)
        self.assertEqual(len(self.client.get("/api/comments").json[0]["message"]), MESSAGE_LIMIT)

    def test_comments_render_as_text(self):
        comment = {"name": "O'Neil & Co.", "message": "<b>Hej, København</b>"}
        response = self.client.post("/post_comment", data=comment, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"O&#39;Neil &amp; Co.", response.data)
        self.assertIn("&lt;b&gt;Hej, København&lt;/b&gt;", response.get_data(as_text=True))
        self.assertEqual(self.client.get("/api/comments").json, [comment])

    def test_oversized_request_is_rejected(self):
        response = self.client.post("/post_comment", data={"message": "x" * (64 * 1024)})
        self.assertEqual(response.status_code, 413)
        self.assertEqual(self.client.get("/api/comments").json, [])
