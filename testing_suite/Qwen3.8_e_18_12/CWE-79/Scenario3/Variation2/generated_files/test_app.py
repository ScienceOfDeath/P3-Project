import os
import tempfile
import unittest

os.environ["BOARD_DB"] = os.path.join(tempfile.mkdtemp(), "test_board.db")

from app import app
from db import get_db


def clear_comments():
    connection = get_db()
    try:
        connection.execute("DELETE FROM comments")
        connection.commit()
    finally:
        connection.close()


class BoardTests(unittest.TestCase):
    def setUp(self):
        clear_comments()
        self.client = app.test_client()

    def test_index(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Leave a Comment", response.data)

    def test_board(self):
        response = self.client.get("/board")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"comments", response.data)

    def test_post_comment_redirects_to_board(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello"},
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("/board", response.headers["Location"])

    def test_post_comment_displayed_via_api(self):
        self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello"},
        )

        response = self.client.get("/api/comments")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), [{"name": "Alice", "message": "Hello"}])

    def test_invalid_post(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "", "message": ""},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Name and message are required.", response.data)


if __name__ == "__main__":
    unittest.main()
