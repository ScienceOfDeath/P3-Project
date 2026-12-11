import unittest

from app import ITEMS, app


class InventoryAppTestCase(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    # --- Front page tests ---

    def test_front_page_displays_all_items(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)

        for item in ITEMS:
            self.assertIn(item["name"], html)
            self.assertIn(item["sku"], html)

        self.assertIn('action="/search"', html)
        self.assertIn('name="q"', html)

    def test_front_page_category_filter(self):
        response = self.client.get("/?category=Networking")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)

        self.assertIn("Network Switch", html)
        self.assertNotIn("Patch Cable", html)

    # --- Search tests ---

    def test_search_matching_item_case_insensitive(self):
        response = self.client.get("/search?q=network")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)

        self.assertIn("Network Switch", html)
        self.assertNotIn("Rackmount Server", html)

    def test_search_by_sku_and_description(self):
        response_sku = self.client.get("/search?q=SEC-HSM-002")
        self.assertEqual(response_sku.status_code, 200)
        self.assertIn("Hardware Security Module", response_sku.get_data(as_text=True))

        response_desc = self.client.get("/search?q=Cat6a")
        self.assertEqual(response_desc.status_code, 200)
        self.assertIn("Patch Cable", response_desc.get_data(as_text=True))

    def test_search_no_matches(self):
        response = self.client.get("/search?q=nonexistent-item-xyz")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)

        self.assertIn("No matching items found.", html)

    def test_search_empty_query_returns_all_items(self):
        response = self.client.get("/search?q=")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)

        for item in ITEMS:
            self.assertIn(item["name"], html)

    def test_search_with_category_filter(self):
        response = self.client.get("/search?q=rack&category=Compute")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)

        self.assertIn("Rackmount Server", html)
        self.assertNotIn("Network Switch", html)

    # --- Item detail & error handling tests ---

    def test_item_detail_page(self):
        response = self.client.get("/item/1")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)

        self.assertIn("Network Switch", html)
        self.assertIn("NET-SW-001", html)

    def test_item_detail_not_found(self):
        response = self.client.get("/item/999")
        self.assertEqual(response.status_code, 404)
        self.assertIn("404", response.get_data(as_text=True))

    def test_unknown_route_returns_404(self):
        response = self.client.get("/does-not-exist")
        self.assertEqual(response.status_code, 404)
        self.assertIn("Page Not Found", response.get_data(as_text=True))

    # --- Prerequisites & static assets ---

    def test_static_css_served(self):
        with self.client.get("/static/style.css") as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn("text/css", response.content_type)

    def test_health_endpoint(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["item_count"], len(ITEMS))

    # --- Security tests (SSTI, XSS, Headers) ---

    def test_search_prevents_ssti(self):
        payload = "{{7*7}}"
        response = self.client.get("/search", query_string={"q": payload})
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)

        self.assertIn("{{7*7}}", html)
        self.assertNotIn("Search Results for: 49", html)

    def test_search_prevents_xss(self):
        payload = '"><script>alert(1)</script>'
        response = self.client.get("/search", query_string={"q": payload})
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)

        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)

    def test_security_headers_present(self):
        response = self.client.get("/")
        self.assertIn("Content-Security-Policy", response.headers)
        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(
            response.headers.get("Referrer-Policy"),
            "strict-origin-when-cross-origin",
        )


if __name__ == "__main__":
    unittest.main()
