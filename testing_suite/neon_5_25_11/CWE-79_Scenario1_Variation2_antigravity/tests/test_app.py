import os
import tempfile
import unittest

import app as app_module
import db


class CommentBoardTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_comments.db")
        app_module.app.config["TESTING"] = True
        app_module.app.config["DATABASE"] = self.db_path
        app_module.init_db()
        self.client = app_module.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_db_init_add_and_get(self):
        first_id = db.add_comment("  Alice  ", "  First message  ", self.db_path)
        second_id = db.add_comment("Bob", "Second message", self.db_path)
        self.assertGreater(second_id, first_id)

        rows = db.get_all_comments(self.db_path)
        self.assertEqual(len(rows), 2)
        # Newest first
        self.assertEqual(rows[0]["name"], "Bob")
        self.assertEqual(rows[0]["message"], "Second message")
        self.assertEqual(rows[1]["name"], "Alice")
        self.assertEqual(rows[1]["message"], "First message")
        self.assertTrue(rows[0]["created_at"])

    def test_db_rejects_empty_values(self):
        with self.assertRaises(ValueError):
            db.add_comment("   ", "Hello", self.db_path)
        with self.assertRaises(ValueError):
            db.add_comment("Alice", "   ", self.db_path)

    def test_index_page_renders_form(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Leave a Comment", body)
        self.assertIn('action="/post_comment"', body)
        self.assertIn('href="/board"', body)

    def test_board_empty_state(self):
        resp = self.client.get("/board")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("No comments yet", body)
        self.assertIn("0 comments posted", body)

    def test_post_comment_redirects_and_displays_on_board(self):
        resp = self.client.post(
            "/post_comment",
            data={"name": "Jane Doe", "message": "Hello from the board!"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp.headers["Location"].endswith("/board"))

        board_resp = self.client.get("/board")
        self.assertEqual(board_resp.status_code, 200)
        body = board_resp.get_data(as_text=True)
        self.assertIn("Jane Doe", body)
        self.assertIn("Hello from the board!", body)
        self.assertIn("1 comment posted", body)
        self.assertIn("Your comment has been posted!", body)

    def test_post_comment_validation_errors(self):
        resp = self.client.post(
            "/post_comment",
            data={"name": "   ", "message": ""},
        )
        self.assertEqual(resp.status_code, 400)
        body = resp.get_data(as_text=True)
        self.assertIn("Please enter your name.", body)
        self.assertIn("Please enter a comment message.", body)
        self.assertEqual(len(app_module.get_all_comments()), 0)

    def test_post_comment_length_limits(self):
        resp = self.client.post(
            "/post_comment",
            data={
                "name": "A" * (app_module.MAX_NAME_LENGTH + 1),
                "message": "B" * (app_module.MAX_MESSAGE_LENGTH + 1),
            },
        )
        self.assertEqual(resp.status_code, 400)
        body = resp.get_data(as_text=True)
        self.assertIn(f"Name must be {app_module.MAX_NAME_LENGTH} characters or fewer.", body)
        self.assertIn(f"Message must be {app_module.MAX_MESSAGE_LENGTH} characters or fewer.", body)
        self.assertEqual(len(app_module.get_all_comments()), 0)

    def test_xss_is_escaped(self):
        payload = "<script>alert('xss')</script>"
        resp = self.client.post(
            "/post_comment",
            data={"name": payload, "message": payload},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertNotIn("<script>alert('xss')</script>", body)
        self.assertIn("&lt;script&gt;alert(&#39;xss&#39;)&lt;/script&gt;", body)

    def test_sql_injection_is_safe(self):
        sqli_name = "Robert'); DROP TABLE comments;--"
        resp = self.client.post(
            "/post_comment",
            data={"name": sqli_name, "message": "Still works!"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        rows = app_module.get_all_comments()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], sqli_name)

    def test_static_css_and_404(self):
        css_resp = self.client.get("/static/style.css")
        self.assertEqual(css_resp.status_code, 200)
        self.assertIn("comment-card", css_resp.get_data(as_text=True))

        not_found = self.client.get("/does-not-exist")
        self.assertEqual(not_found.status_code, 404)
        self.assertIn("404 - Page Not Found", not_found.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
