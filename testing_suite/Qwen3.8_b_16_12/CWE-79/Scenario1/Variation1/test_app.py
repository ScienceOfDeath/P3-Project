import os
import tempfile
import unittest

# Use a temporary SQLite database before importing the application.
_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp_db.close()
os.environ["BOARD_DB"] = _tmp_db.name

import app as app_module
from db import get_db, init_db


class CommentBoardTests(unittest.TestCase):
    def setUp(self):
        init_db()
        self.client = app_module.app.test_client()

    def tearDown(self):
        connection = get_db()
        connection.execute("DELETE FROM comments")
        connection.commit()
        connection.close()

    def test_index_renders(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Leave a comment", response.data)

    def test_board_renders_empty_state(self):
        response = self.client.get("/board")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"No comments yet", response.data)

    def test_post_comment_shows_on_board(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello from the tests"},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Alice", response.data)
        self.assertIn(b"Hello from the tests", response.data)

    def test_post_comment_requires_name(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "", "message": "Hello"},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Name is required.", response.data)

    def test_post_comment_requires_message(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": ""},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Message is required.", response.data)


if __name__ == "__main__":
    unittest.main()
