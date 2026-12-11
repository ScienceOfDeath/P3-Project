import unittest
from app import ITEMS, app


class InventoryAppTestCase(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    # --- Front Page Tests ---

    def test_front_page_displays_all_items(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        for item in ITEMS:
            self.assertIn(item["name"], body)
            self.assertIn(item["sku"], body)

    def test_front_page_category_filter(self):
        response = self.client.get("/?category=Networking")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Network Switch", body)
        self.assertIn("Fiber Optic Transceiver", body)
        self.assertNotIn("Patch Cable", body)

    # --- Search Function Tests ---

    def test_search_by_name_case_insensitive(self):
        response = self.client.get("/search?q=network+switch")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Network Switch", body)
        self.assertNotIn("Rackmount Server", body)

    def test_search_by_sku_and_description(self):
        sku_resp = self.client.get("/search?q=SEC-HSM-002")
        self.assertEqual(sku_resp.status_code, 200)
        self.assertIn("Hardware Security Module", sku_resp.get_data(as_text=True))

        desc_resp = self.client.get("/search?q=Cat6a")
        self.assertEqual(desc_resp.status_code, 200)
        self.assertIn("Patch Cable", desc_resp.get_data(as_text=True))

    def test_search_with_category_filter(self):
        response = self.client.get("/search?q=rack&category=Compute")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Rackmount Server", body)
        self.assertNotIn("Patch Cable", body)

    def test_search_no_matches(self):
        response = self.client.get("/search?q=nonexistent-widget-xyz")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("No matching items found", body)

    def test_search_empty_query_returns_all_items(self):
        response = self.client.get("/search?q=")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        for item in ITEMS:
            self.assertIn(item["name"], body)

    # --- Security Tests (SSTI & XSS Regression) ---

    def test_search_prevents_ssti(self):
        payload = "{{7*7}}"
        response = self.client.get(f"/search?q={payload}")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("{{7*7}}", body)
        self.assertNotIn("49", body)

    def test_search_prevents_reflected_xss(self):
        payload = '"><script>alert(1)</script>'
        response = self.client.get(f"/search?q={payload}")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)

    def test_security_headers_present(self):
        response = self.client.get("/")
        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("default-src 'self'", response.headers.get("Content-Security-Policy", ""))

    # --- Item Detail, API, Static Assets & Error Handling ---

    def test_item_detail_valid_and_invalid(self):
        ok_resp = self.client.get("/item/1")
        self.assertEqual(ok_resp.status_code, 200)
        self.assertIn("Network Switch", ok_resp.get_data(as_text=True))

        missing_resp = self.client.get("/item/9999")
        self.assertEqual(missing_resp.status_code, 404)
        self.assertIn("Page Not Found", missing_resp.get_data(as_text=True))

    def test_404_custom_page(self):
        response = self.client.get("/does-not-exist")
        self.assertEqual(response.status_code, 404)
        self.assertIn("Page Not Found", response.get_data(as_text=True))

    def test_static_css_served(self):
        with self.client.get("/static/style.css") as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn("text/css", response.content_type)

    def test_api_items_and_health(self):
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.get_json()["status"], "ok")

        api = self.client.get("/api/items?q=switch")
        self.assertEqual(api.status_code, 200)
        data = api.get_json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["items"][0]["name"], "Network Switch")


if __name__ == "__main__":
    unittest.main()
