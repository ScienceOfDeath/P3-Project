import importlib
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class MessageBoardTests(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.environ["BOARD_DB"] = self.db_path

        db_module = importlib.import_module("db")
        importlib.reload(db_module)

        app_module = importlib.import_module("app")
        importlib.reload(app_module)

        self.client = app_module.app.test_client()

    def tearDown(self):
        os.environ.pop("BOARD_DB", None)

        try:
            os.close(self.db_fd)
        except OSError:
            pass

        try:
            os.unlink(self.db_path)
        except OSError:
            pass

    def test_index_renders(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Leave a comment", response.data)

    def test_post_comment_redirects_to_board(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("/board", response.headers["Location"])

    def test_comment_is_displayed_after_posting(self):
        self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello world"}
        )

        response = self.client.get("/board")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Alice", response.data)
        self.assertIn(b"Hello world", response.data)

    def test_empty_comment_is_rejected(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "   ", "message": "   "}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Name and message are required", response.data)

    def test_api_returns_comments(self):
        self.client.post(
            "/post_comment",
            data={"name": "Bob", "message": "API comment"}
        )

        response = self.client.get("/api/comments")
        self.assertEqual(response.status_code, 200)

        payload = response.get_json()
        self.assertEqual(payload[0]["name"], "Bob")
        self.assertEqual(payload[0]["message"], "API comment")


if __name__ == "__main__":
    unittest.main()
