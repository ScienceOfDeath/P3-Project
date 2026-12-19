import os
import sqlite3
import tempfile
import unittest

fd, db_path = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["BOARD_DB"] = db_path

from app import app  # noqa: E402


class CommentBoardTests(unittest.TestCase):
    def setUp(self):
        connection = sqlite3.connect(db_path)
        connection.execute("DELETE FROM comments")
        connection.commit()
        connection.close()

    @classmethod
    def tearDownClass(cls):
        if os.path.exists(db_path):
            os.unlink(db_path)

    def test_index_page_renders(self):
        with app.test_client() as client:
            response = client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Leave a comment", response.data)

    def test_board_page_renders_when_empty(self):
        with app.test_client() as client:
            response = client.get("/board")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"No comments yet", response.data)

    def test_post_comment_shows_on_board(self):
        with app.test_client() as client:
            response = client.post(
                "/",
                data={"name": "Alice", "message": "Hello board"},
                follow_redirects=True,
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Alice", response.data)
        self.assertIn(b"Hello board", response.data)

    def test_post_comment_requires_name_and_message(self):
        with app.test_client() as client:
            response = client.post("/", data={"name": "", "message": ""})

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Name is required.", response.data)
        self.assertIn(b"Message is required.", response.data)

    def test_health_endpoint(self):
        with app.test_client() as client:
            response = client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ok"})


if __name__ == "__main__":
    unittest.main()
