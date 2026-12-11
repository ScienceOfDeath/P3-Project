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

        for item in ITEMS:
            self.assertIn(item["name"], body)
            self.assertIn(item["sku"], body)
            self.assertIn(f'/item/{item["id"]}', body)

        self.assertIn('action="/search"', body)
        self.assertIn('/static/style.css', body)

    def test_search_by_name_case_insensitive(self):
        response = self.client.get("/search?q=switch")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)

        self.assertIn("Network Switch", body)
        self.assertNotIn("Patch Cable", body)
        self.assertIn("Found 1 matching item", body)

    def test_search_by_category_and_sku(self):
        res_cat = self.client.get("/search?q=Security")
        self.assertEqual(res_cat.status_code, 200)
        self.assertIn("Hardware Security Module", res_cat.get_data(as_text=True))

        res_sku = self.client.get("/search?q=CAB-CAT6A")
        self.assertEqual(res_sku.status_code, 200)
        self.assertIn("Patch Cable", res_sku.get_data(as_text=True))

    def test_search_empty_query_returns_all_items(self):
        response = self.client.get("/search?q=   ")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)

        for item in ITEMS:
            self.assertIn(item["name"], body)

    def test_search_no_results(self):
        response = self.client.get("/search?q=nonexistenthardwarexyz")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)

        self.assertIn("No matching items found", body)
        self.assertIn("Found 0 matching items", body)

    def test_search_prevents_ssti_and_xss(self):
        ssti_response = self.client.get("/search?q={{7*7}}")
        self.assertEqual(ssti_response.status_code, 200)
        ssti_body = ssti_response.get_data(as_text=True)
        self.assertIn("{{7*7}}", ssti_body)
        self.assertNotIn("49", ssti_body)

        xss_payload = '<script>alert("xss")</script>'
        xss_response = self.client.get("/search", query_string={"q": xss_payload})
        self.assertEqual(xss_response.status_code, 200)
        xss_body = xss_response.get_data(as_text=True)
        self.assertNotIn(xss_payload, xss_body)
        self.assertIn("&lt;script&gt;alert(&#34;xss&#34;)&lt;/script&gt;", xss_body)

    def test_item_detail_found_and_not_found(self):
        ok_response = self.client.get("/item/1")
        self.assertEqual(ok_response.status_code, 200)
        self.assertIn("Network Switch", ok_response.get_data(as_text=True))
        self.assertIn("NET-SW-24P", ok_response.get_data(as_text=True))

        missing_response = self.client.get("/item/999")
        self.assertEqual(missing_response.status_code, 404)
        self.assertIn("404", missing_response.get_data(as_text=True))

    def test_static_css_and_health_and_security_headers(self):
        with self.client.get("/static/style.css") as css_response:
            self.assertEqual(css_response.status_code, 200)
            self.assertIn("--primary:", css_response.get_data(as_text=True))

        health_response = self.client.get("/health")
        self.assertEqual(health_response.status_code, 200)
        self.assertEqual(health_response.get_json(), {"status": "ok", "item_count": len(ITEMS)})

        self.assertEqual(health_response.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(health_response.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(health_response.headers.get("Content-Security-Policy"), "default-src 'self'")

    def test_unknown_route_returns_custom_404(self):
        response = self.client.get("/does-not-exist")
        self.assertEqual(response.status_code, 404)
        self.assertIn("Page Not Found", response.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
