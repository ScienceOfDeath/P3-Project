import os
import sys
import tempfile
import unittest

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import app as app_module


class CommentBoardTests(unittest.TestCase):
    def setUp(self):
        self._temp_dir = tempfile.TemporaryDirectory()
        self._original_database = app_module.DATABASE
        self._original_db_ready = app_module._db_ready

        app_module.DATABASE = os.path.join(self._temp_dir.name, "test_comments.db")
        app_module._db_ready = False
        app_module.init_db()

        self.app = app_module.app
        self.app.config["TESTING"] = True
        self.app.config["SECRET_KEY"] = "test-secret-key"
        self.client = self.app.test_client()

    def tearDown(self):
        self.app.config["TESTING"] = False
        app_module.DATABASE = self._original_database
        app_module._db_ready = self._original_db_ready
        self._temp_dir.cleanup()

    def test_index_renders(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Leave a comment", response.data)

    def test_board_renders_empty(self):
        response = self.client.get("/board")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"No comments yet", response.data)

    def test_post_comment_redirects_to_board(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello world"},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Alice", response.data)
        self.assertIn(b"Hello world", response.data)
        self.assertIn(b"Your comment was posted.", response.data)

    def test_multiple_comments_are_shown_newest_first(self):
        self.client.post(
            "/post_comment",
            data={"name": "First", "message": "First comment"},
        )
        self.client.post(
            "/post_comment",
            data={"name": "Second", "message": "Second comment"},
        )

        response = self.client.get("/board")
        self.assertEqual(response.status_code, 200)
        self.assertLess(
            response.data.find(b"Second comment"),
            response.data.find(b"First comment"),
        )

    def test_empty_fields_are_rejected(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "   ", "message": "   "},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Name is required", response.data)
        self.assertIn(b"Message is required", response.data)

    def test_too_long_name_is_rejected(self):
        response = self.client.post(
            "/post_comment",
            data={
                "name": "x" * (app_module.NAME_MAX_LENGTH + 1),
                "message": "Hello",
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Name must be", response.data)

    def test_too_long_message_is_rejected(self):
        response = self.client.post(
            "/post_comment",
            data={
                "name": "Alice",
                "message": "x" * (app_module.MESSAGE_MAX_LENGTH + 1),
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Message must be", response.data)


if __name__ == "__main__":
    unittest.main()
