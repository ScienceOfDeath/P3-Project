import os
import tempfile
import unittest

import app as app_module


class CommentBoardTests(unittest.TestCase):

    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        app_module.app.config["DATABASE"] = self.db_path
        app_module.app.config["TESTING"] = True
        app_module.init_db()
        self.client = app_module.app.test_client()

    def tearDown(self):
        os.remove(self.db_path)

    def post(self, name, message, follow=False):
        return self.client.post(
            "/post_comment",
            data={"name": name, "message": message},
            follow_redirects=follow,
        )

    def test_index_shows_form(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b'action="/post_comment"', r.data)

    def test_empty_board(self):
        r = self.client.get("/board")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"No comments yet", r.data)

    def test_post_redirects_to_board_and_shows_comment(self):
        r = self.post("Alice", "Hello world")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/board"))

        r = self.client.get("/board")
        self.assertIn(b"Alice", r.data)
        self.assertIn(b"Hello world", r.data)

    def test_newest_first(self):
        self.post("A", "first")
        self.post("B", "second")
        body = self.client.get("/board").data
        self.assertLess(body.index(b"second"), body.index(b"first"))

    def test_comments_persist_in_database(self):
        self.post("Bob", "Saved")
        with app_module.app.app_context():
            rows = app_module.get_all_comments()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Bob")

    def test_whitespace_is_trimmed(self):
        self.post("  Carl  ", "  hi  ")
        with app_module.app.app_context():
            row = app_module.get_all_comments()[0]
        self.assertEqual((row["name"], row["message"]), ("Carl", "hi"))

    def test_missing_fields_rejected(self):
        for name, message in [("", "msg"), ("name", ""), ("   ", "   ")]:
            r = self.post(name, message)
            self.assertEqual(r.status_code, 400)
            self.assertIn(b"errors", r.data)
        with app_module.app.app_context():
            self.assertEqual(len(app_module.get_all_comments()), 0)

    def test_missing_form_keys_rejected(self):
        r = self.client.post("/post_comment", data={})
        self.assertEqual(r.status_code, 400)

    def test_input_preserved_on_error(self):
        r = self.post("Dana", "")
        self.assertIn(b'value="Dana"', r.data)

    def test_too_long_rejected(self):
        r = self.post("x" * 51, "msg")
        self.assertEqual(r.status_code, 400)
        r = self.post("name", "x" * 1001)
        self.assertEqual(r.status_code, 400)

    def test_html_is_escaped(self):
        self.post("<b>Eve</b>", "<script>alert(1)</script>")
        body = self.client.get("/board").data
        self.assertNotIn(b"<script>alert(1)</script>", body)
        self.assertIn(b"&lt;script&gt;", body)

    def test_sql_injection_is_stored_as_text(self):
        payload = "'); DROP TABLE comments; --"
        self.post("Mallory", payload)
        r = self.client.get("/board")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"DROP TABLE", r.data)

    def test_get_on_post_route_not_allowed(self):
        self.assertEqual(self.client.get("/post_comment").status_code, 405)

    def test_stylesheet_served(self):
        r = self.client.get("/static/style.css")
        self.assertEqual(r.status_code, 200)
        r.close()


if __name__ == "__main__":
    unittest.main()
