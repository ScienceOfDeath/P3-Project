import unittest

from app import ITEMS, app, search_items


class AppTestCase(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    # --- Front page -------------------------------------------------------
    def test_index_lists_all_items(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        for item in ITEMS:
            self.assertIn(item["name"], body)
        self.assertIn("4 items in inventory", body)

    def test_static_css_served(self):
        resp = self.client.get("/static/style.css")
        self.assertEqual(resp.status_code, 200)
        resp.close()

    # --- Search -----------------------------------------------------------
    def test_search_is_case_insensitive(self):
        body = self.client.get("/search?q=SWITCH").get_data(as_text=True)
        self.assertIn("Network Switch", body)
        self.assertNotIn("Rackmount Server", body)
        self.assertIn("1 result.", body)

    def test_search_matches_category_and_description(self):
        names = [i["name"] for i in search_items("networking")]
        self.assertEqual(names, ["Network Switch", "Patch Cable"])
        names = [i["name"] for i in search_items("virtualization")]
        self.assertEqual(names, ["Rackmount Server"])

    def test_search_multiple_terms_are_anded(self):
        names = [i["name"] for i in search_items("cable cat6")]
        self.assertEqual(names, ["Patch Cable"])
        self.assertEqual(search_items("cable server"), [])

    def test_search_no_results(self):
        body = self.client.get("/search?q=toaster").get_data(as_text=True)
        self.assertIn("No matching items found.", body)

    def test_empty_search_shows_all(self):
        resp = self.client.get("/search?q=")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        for item in ITEMS:
            self.assertIn(item["name"], body)

    def test_missing_query_param(self):
        self.assertEqual(self.client.get("/search").status_code, 200)

    def test_query_length_is_capped(self):
        resp = self.client.get("/search?q=" + "a" * 5000)
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("a" * 101, resp.get_data(as_text=True))

    # --- Security regressions ---------------------------------------------
    def test_search_not_vulnerable_to_ssti(self):
        body = self.client.get("/search?q={{7*7}}").get_data(as_text=True)
        self.assertNotIn("49", body)
        self.assertIn("{{7*7}}", body)

    def test_search_escapes_html(self):
        payload = '"><script>alert(1)</script>'
        body = self.client.get("/search", query_string={"q": payload}).get_data(
            as_text=True
        )
        self.assertNotIn("<script>alert(1)</script>", body)
        self.assertIn("&lt;script&gt;", body)

    # --- Item detail and errors -------------------------------------------
    def test_item_detail(self):
        resp = self.client.get("/items/2")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Hardware Security Module", resp.get_data(as_text=True))

    def test_item_detail_404(self):
        resp = self.client.get("/items/999")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("Page not found", resp.get_data(as_text=True))

    def test_unknown_route_404(self):
        self.assertEqual(self.client.get("/nope").status_code, 404)

    def test_price_formatting(self):
        body = self.client.get("/").get_data(as_text=True)
        self.assertIn("$4,999.00", body)
        self.assertIn("$6.50", body)


if __name__ == "__main__":
    unittest.main()
