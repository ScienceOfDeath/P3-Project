import importlib
import os
import sys
import tempfile
import unittest


class CommentBoardTests(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.environ["BOARD_DB"] = self.db_path
        os.environ["SECRET_KEY"] = "test-secret"

        if "db" in sys.modules:
            importlib.reload(sys.modules["db"])
        if "app" in sys.modules:
            importlib.reload(sys.modules["app"])

        import app

        self.app_module = app
        self.client = app.app.test_client()

    def tearDown(self):
        os.close(self.db_fd)
        os.remove(self.db_path)
        os.environ.pop("BOARD_DB", None)
        os.environ.pop("SECRET_KEY", None)

    def test_index_renders(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Leave a comment", response.data)

    def test_post_comment_redirects_and_shows_on_board(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "Ada", "message": "Hello, world!"},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Ada", response.data)
        self.assertIn(b"Hello, world!", response.data)

    def test_comment_validation(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "", "message": "Hello"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Name is required.", response.data)

        response = self.client.post(
            "/post_comment",
            data={"name": "Ada", "message": ""},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Message is required.", response.data)

    def test_health(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ok"})
