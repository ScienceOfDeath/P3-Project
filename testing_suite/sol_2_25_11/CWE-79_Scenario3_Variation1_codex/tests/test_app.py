import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

with TemporaryDirectory() as setup_directory:
    with patch.dict("os.environ", {"BOARD_DB": str(Path(setup_directory) / "board.db")}):
        from app import create_app


class MessageBoardTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "board.db"
        self.config = {"TESTING": True, "BOARD_DB": self.database}
        self.client = create_app(self.config).test_client()

    def test_initial_pages(self):
        self.assertIn(b"Leave a comment", self.client.get("/").data)
        self.assertIn(b"No comments yet.", self.client.get("/board").data)
        with self.client.get("/static/style.css") as response:
            self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/comments").json, [])

    def test_post_redirects_to_board_and_refresh_does_not_resubmit(self):
        data = {"name": "  Avery  ", "message": "  Hello, board!\nSecond line.  "}
        response = self.client.post("/post_comment", data=data)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.location, "/board")
        for _ in range(2):
            board = self.client.get(response.location)
            self.assertEqual(board.status_code, 200)
            self.assertEqual(board.data.count(b"<h2>Avery</h2>"), 1)
            self.assertIn(b"Hello, board!\nSecond line.", board.data)
        self.assertEqual(self.client.get("/api/comments").json, [
            {"name": "Avery", "message": "Hello, board!\nSecond line."}
        ])

    def test_invalid_fields_are_reported_and_valid_input_is_retained(self):
        for data in ({}, {"name": " ", "message": "\t"}):
            with self.subTest(data=data):
                response = self.client.post("/post_comment", data=data)
                self.assertEqual(response.status_code, 400)
                self.assertIn(b"Enter your name.", response.data)
                self.assertIn(b"Enter a comment.", response.data)

        response = self.client.post("/post_comment", data={"name": "Avery", "message": ""})
        self.assertEqual(response.status_code, 400)
        self.assertIn(b'value="Avery"', response.data)
        self.assertEqual(self.client.get("/api/comments").json, [])

    def test_field_and_request_limits(self):
        response = self.client.post("/post_comment", data={"name": "ñ" * 81, "message": "文" * 2001})
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Use 80 characters or fewer", response.data)
        self.assertIn(b"Use 2,000 characters or fewer", response.data)

        response = self.client.post("/post_comment", data={"name": "Avery", "message": "a" * 65536})
        self.assertEqual(response.status_code, 413)
        self.assertEqual(self.client.get("/api/comments").json, [])

        data = {"name": "ñ" * 80, "message": "文" * 2000}
        self.assertEqual(self.client.post("/post_comment", data=data).status_code, 303)
        self.assertEqual(self.client.get("/api/comments").json, [data])

    def test_html_and_punctuation_are_stored_and_displayed_as_text(self):
        data = {"name": "O'Connor & Co", "message": "<em>Example</em> & café"}
        response = self.client.post("/post_comment", data=data, follow_redirects=True)
        self.assertIn(b"O&#39;Connor &amp; Co", response.data)
        self.assertIn("&lt;em&gt;Example&lt;/em&gt; &amp; café".encode(), response.data)
        self.assertEqual(self.client.get("/api/comments").json, [data])

    def test_existing_comments_survive_reopening_and_keep_newest_first_order(self):
        legacy_database = self.database.with_name("legacy.db")
        with closing(sqlite3.connect(legacy_database)) as connection, connection:
            connection.execute(
                """CREATE TABLE comments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    message TEXT NOT NULL
                )"""
            )
            connection.execute("INSERT INTO comments (name, message) VALUES ('Sam', 'Earlier post')")

        config = {**self.config, "BOARD_DB": legacy_database}
        client = create_app(config).test_client()
        latest = {"name": "Robin", "message": "Latest post"}
        self.assertEqual(client.post("/post_comment", data=latest).status_code, 303)

        reopened = create_app(config).test_client()
        self.assertEqual(reopened.get("/api/comments").json, [
            latest,
            {"name": "Sam", "message": "Earlier post"},
        ])
        board = reopened.get("/board").data
        self.assertLess(board.index(b"Latest post"), board.index(b"Earlier post"))
