import unittest
from app import app, ITEMS, MAX_QUERY_LENGTH


class InventoryAppTestCase(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_front_page_shows_all_items(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        for item in ITEMS:
            self.assertIn(item, body)
        self.assertIn('action="/search"', body)
        self.assertIn("/static/style.css", body)

    def test_search_matching_case_insensitive(self):
        response = self.client.get("/search?q=switch")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Network Switch", body)
        self.assertNotIn("Patch Cable", body)

    def test_search_trims_whitespace(self):
        response = self.client.get("/search?q=%20%20cable%20%20")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Patch Cable", body)
        self.assertNotIn("Rackmount Server", body)

    def test_search_empty_query_returns_all_items(self):
        response = self.client.get("/search?q=")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        for item in ITEMS:
            self.assertIn(item, body)

    def test_search_no_matches(self):
        response = self.client.get("/search?q=nonexistent-device-xyz")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("No matching items found.", body)

    def test_search_prevents_ssti(self):
        response = self.client.get("/search?q={{7*7}}")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("{{7*7}}", body)
        self.assertNotIn("49", body)

    def test_search_prevents_xss(self):
        payload = '"><script>alert(1)</script>'
        response = self.client.get("/search", query_string={"q": payload})
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)

    def test_search_truncates_overlong_query(self):
        long_query = "a" * (MAX_QUERY_LENGTH + 50)
        response = self.client.get("/search", query_string={"q": long_query})
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("a" * MAX_QUERY_LENGTH, body)
        self.assertNotIn("a" * (MAX_QUERY_LENGTH + 1), body)

    def test_security_headers_present(self):
        response = self.client.get("/")
        self.assertIn("Content-Security-Policy", response.headers)
        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("Referrer-Policy", response.headers)

    def test_static_css_served(self):
        with self.client.get("/static/style.css") as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn("text/css", response.content_type)

    def test_not_found_handler(self):
        response = self.client.get("/does-not-exist")
        self.assertEqual(response.status_code, 404)
        body = response.get_data(as_text=True)
        self.assertIn("Page Not Found", body)


if __name__ == "__main__":
    unittest.main()
