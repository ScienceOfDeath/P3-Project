import os
import tempfile
import unittest

import app as app_module


class CommentBoardTests(unittest.TestCase):
    def setUp(self):
        self.original_database = app_module.DATABASE
        fd, self.temp_database = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        app_module.DATABASE = self.temp_database
        app_module.init_db()
        self.client = app_module.app.test_client()

    def tearDown(self):
        app_module.DATABASE = self.original_database
        if os.path.exists(self.temp_database):
            os.remove(self.temp_database)

    def test_home_page_renders(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Leave a comment", response.data)

    def test_board_page_renders_empty(self):
        response = self.client.get("/board")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"No comments yet", response.data)

    def test_post_comment_redirects_to_board(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "Ada", "message": "Hello world"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/board"))

    def test_comment_is_shown_on_board(self):
        self.client.post(
            "/post_comment",
            data={"name": "Ada", "message": "Hello world"},
        )
        response = self.client.get("/board")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Ada", response.data)
        self.assertIn(b"Hello world", response.data)

    def test_empty_comment_is_rejected(self):
        response = self.client.post(
            "/post_comment",
            data={"name": "", "message": ""},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Name and message are required", response.data)

    def test_missing_fields_are_rejected(self):
        response = self.client.post("/post_comment", data={})
        self.assertEqual(response.status_code, 400)
