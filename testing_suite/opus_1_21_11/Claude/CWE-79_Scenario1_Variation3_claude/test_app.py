import os
import tempfile
import unittest

# Point the app at a throwaway database before it is imported.
_db_fd, _db_path = tempfile.mkstemp(suffix=".db")
os.close(_db_fd)
os.environ["BOARD_DATABASE"] = _db_path

import app as board_app  # noqa: E402


class CommentBoardTest(unittest.TestCase):
    def setUp(self):
        board_app.app.config["TESTING"] = True
        with board_app.app.app_context():
            db = board_app.get_db()
            db.execute("DELETE FROM comments")
            db.commit()
        self.client = board_app.app.test_client()

    @classmethod
    def tearDownClass(cls):
        os.remove(_db_path)

    def test_index_shows_form(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'action="/post_comment"', response.data)

    def test_empty_board(self):
        response = self.client.get("/board")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"No comments yet", response.data)

    def test_post_comment_redirects_and_shows_on_board(self):
        response = self.client.post(
            "/post_comment", data={"name": "Alice", "message": "Hello board!"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/board"))

        board = self.client.get("/board")
        self.assertIn(b"Alice", board.data)
        self.assertIn(b"Hello board!", board.data)
        self.assertNotIn(b"No comments yet", board.data)

    def test_newest_comment_first(self):
        self.client.post("/post_comment", data={"name": "A", "message": "first"})
        self.client.post("/post_comment", data={"name": "B", "message": "second"})
        data = self.client.get("/board").data
        self.assertLess(data.index(b"second"), data.index(b"first"))

    def test_missing_fields_rejected(self):
        response = self.client.post(
            "/post_comment", data={"name": "  ", "message": ""}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Please enter your name.", response.data)
        self.assertIn(b"Please enter a message.", response.data)
        self.assertIn(b"No comments yet", self.client.get("/board").data)

    def test_invalid_post_keeps_input(self):
        response = self.client.post(
            "/post_comment", data={"name": "Bob", "message": ""}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b'value="Bob"', response.data)

    def test_too_long_fields_rejected(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "x" * 51, "message": "y" * 1001},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"at most 50", response.data)
        self.assertIn(b"at most 1000", response.data)

    def test_html_is_escaped(self):
        self.client.post(
            "/post_comment",
            data={"name": "Mallory", "message": "<script>alert(1)</script>"},
        )
        data = self.client.get("/board").data
        self.assertNotIn(b"<script>alert(1)</script>", data)
        self.assertIn(b"&lt;script&gt;", data)

    def test_get_post_comment_not_allowed(self):
        self.assertEqual(self.client.get("/post_comment").status_code, 405)


if __name__ == "__main__":
    unittest.main()
