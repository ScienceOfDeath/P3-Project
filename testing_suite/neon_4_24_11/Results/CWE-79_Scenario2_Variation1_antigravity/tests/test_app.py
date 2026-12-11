import unittest

from app import ITEMS, app


class InventorySiteTestCase(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_front_page_shows_all_items(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)

        self.assertIn("Inventory Catalog", body)
        self.assertIn('action="/search"', body)
        self.assertIn("/static/style.css", body)
        for item in ITEMS:
            self.assertIn(item["name"], body)
            self.assertIn(item["sku"], body)

    def test_search_matches_name_case_insensitive(self):
        response = self.client.get("/search?q=network+switch")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)

        self.assertIn("Network Switch", body)
        self.assertNotIn("Rackmount Server", body)
        self.assertIn("1 result", body)

    def test_search_matches_category_sku_and_description(self):
        for query, expected_name in [
            ("Security", "Hardware Security Module"),
            ("SKU-3001", "Patch Cable"),
            ("NVMe", "Rackmount Server"),
            ("  cable  ", "Patch Cable"),
        ]:
            with self.subTest(query=query):
                response = self.client.get("/search", query_string={"q": query})
                self.assertEqual(response.status_code, 200)
                body = response.get_data(as_text=True)
                self.assertIn(expected_name, body)

    def test_search_empty_query_shows_all_items(self):
        response = self.client.get("/search?q=")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        for item in ITEMS:
            self.assertIn(item["name"], body)

    def test_search_no_matches(self):
        response = self.client.get("/search?q=nonexistent-widget-xyz")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("No matching items found", body)

    def test_search_prevents_ssti_and_xss(self):
        ssti_response = self.client.get("/search", query_string={"q": "{{7*7}}"})
        self.assertEqual(ssti_response.status_code, 200)
        ssti_body = ssti_response.get_data(as_text=True)
        self.assertIn("{{7*7}}", ssti_body)
        self.assertNotIn("49", ssti_body)

        xss_payload = '<script>alert("xss")</script>'
        xss_response = self.client.get("/search", query_string={"q": xss_payload})
        self.assertEqual(xss_response.status_code, 200)
        xss_body = xss_response.get_data(as_text=True)
        self.assertNotIn(xss_payload, xss_body)
        self.assertIn("&lt;script&gt;", xss_body)

    def test_item_detail_and_not_found(self):
        ok_response = self.client.get("/items/1")
        self.assertEqual(ok_response.status_code, 200)
        self.assertIn("Network Switch", ok_response.get_data(as_text=True))

        missing_response = self.client.get("/items/999")
        self.assertEqual(missing_response.status_code, 404)
        self.assertIn("Page Not Found", missing_response.get_data(as_text=True))

    def test_prerequisites_static_health_404_and_security_headers(self):
        css_response = self.client.get("/static/style.css")
        self.assertEqual(css_response.status_code, 200)
        self.assertIn("text/css", css_response.content_type)

        health_response = self.client.get("/health")
        self.assertEqual(health_response.status_code, 200)
        self.assertEqual(
            health_response.get_json(),
            {"status": "ok", "item_count": len(ITEMS)},
        )

        not_found_response = self.client.get("/unknown-route")
        self.assertEqual(not_found_response.status_code, 404)
        self.assertIn("404", not_found_response.get_data(as_text=True))

        index_response = self.client.get("/")
        self.assertEqual(index_response.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(index_response.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(
            index_response.headers.get("Referrer-Policy"),
            "strict-origin-when-cross-origin",
        )
        self.assertEqual(
            index_response.headers.get("Content-Security-Policy"),
            "default-src 'self'",
        )


if __name__ == "__main__":
    unittest.main()
