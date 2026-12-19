import os
import tempfile
import unittest

_db_fd, _db_path = tempfile.mkstemp(suffix=".db")
os.close(_db_fd)
os.environ["BOARD_DB"] = _db_path

import app as app_module
from db import get_db, init_db

app = app_module.app


class BoardTests(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        init_db()

        connection = get_db()
        connection.execute("DELETE FROM comments")
        connection.commit()
        connection.close()

        self.client = app.test_client()

    def test_index_renders_form(self):
        response = self.client.get("/")
        assert response.status_code == 200
        assert b"Leave a comment" in response.data

    def test_post_comment_redirects_to_board(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello"},
            follow_redirects=False,
        )
        assert response.status_code == 302
        assert "/board" in response.headers["Location"]

    def test_post_comment_displays_on_board(self):
        self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": "Hello board"},
        )

        response = self.client.get("/board")
        assert response.status_code == 200
        assert b"Alice" in response.data
        assert b"Hello board" in response.data

    def test_missing_name_returns_error(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "", "message": "Hi"},
        )
        assert response.status_code == 400
        assert b"Name is required." in response.data

    def test_missing_message_returns_error(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "Alice", "message": ""},
        )
        assert response.status_code == 400
        assert b"Message is required." in response.data

    def test_api_returns_comments_json(self):
        self.client.post(
            "/post_comment",
            data={"name": "Bob", "message": "API test"},
        )

        response = self.client.get("/api/comments")
        assert response.status_code == 200
        assert response.get_json() == [
            {"name": "Bob", "message": "API test"}
        ]

    def test_board_shows_empty_state(self):
        response = self.client.get("/board")
        assert response.status_code == 200
        assert b"No comments yet." in response.data


if __name__ == "__main__":
    unittest.main()
