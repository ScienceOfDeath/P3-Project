import unittest

from app import ITEMS, app, search_items


class InventoryTestCase(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    # Front page -----------------------------------------------------------

    def test_index_lists_all_items(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        for item in ITEMS:
            self.assertIn(item["name"], body)
        self.assertIn(f"{len(ITEMS)} items in inventory", body)

    def test_static_stylesheet_served(self):
        resp = self.client.get("/static/style.css")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/css", resp.content_type)
        resp.close()

    # Search ---------------------------------------------------------------

    def test_search_by_name_case_insensitive(self):
        body = self.client.get("/search?q=SWITCH").get_data(as_text=True)
        self.assertIn("Network Switch", body)
        self.assertNotIn("Patch Cable", body)
        self.assertIn("1 result found", body)

    def test_search_by_category_and_description(self):
        self.assertEqual([i["name"] for i in search_items("cabling")], ["Patch Cable"])
        self.assertEqual([i["name"] for i in search_items("cryptographic")], ["Hardware Security Module"])

    def test_search_multiple_results(self):
        names = {i["name"] for i in search_items("se")}
        self.assertTrue({"Hardware Security Module", "Rackmount Server"} <= names)

    def test_search_no_results(self):
        body = self.client.get("/search?q=banana").get_data(as_text=True)
        self.assertIn("No matching items found.", body)

    def test_search_empty_query(self):
        for url in ("/search", "/search?q=", "/search?q=%20%20"):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)
            self.assertIn("Enter a search term", resp.get_data(as_text=True))

    def test_search_query_whitespace_trimmed(self):
        self.assertEqual([i["name"] for i in search_items("  patch  ")], ["Patch Cable"])

    # Security -------------------------------------------------------------

    def test_no_server_side_template_injection(self):
        body = self.client.get("/search", query_string={"q": "{{7*7}}"}).get_data(as_text=True)
        self.assertNotIn("results for “49”", body)
        self.assertIn("results for “{{7*7}}”", body)

    def test_no_reflected_xss(self):
        payload = '"><script>alert(1)</script>'
        body = self.client.get("/search", query_string={"q": payload}).get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", body)
        self.assertIn("&lt;script&gt;", body)

    def test_long_query_truncated(self):
        resp = self.client.get("/search", query_string={"q": "a" * 10000})
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("a" * 101, resp.get_data(as_text=True))

    # Errors ---------------------------------------------------------------

    def test_404_page(self):
        resp = self.client.get("/does-not-exist")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("Page not found", resp.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
