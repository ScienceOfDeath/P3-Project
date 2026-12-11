import unittest

from app import ITEMS, app


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_home_lists_inventory_and_links_to_search(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn('action="/search"', response.text)
        self.assertIn('name="q"', response.text)
        for item in ITEMS:
            self.assertIn(f"<li>{item}</li>", response.text)

    def test_search_matches_partial_names_and_ignores_case_and_outer_spaces(self):
        response = self.client.get("/search", query_string={"q": "  W  "})

        self.assertEqual(response.status_code, 200)
        self.assertIn('value="W"', response.text)
        self.assertIn("<li>Network Switch</li>", response.text)
        self.assertIn("<li>Hardware Security Module</li>", response.text)
        self.assertNotIn("<li>Patch Cable</li>", response.text)
        self.assertNotIn("<li>Rackmount Server</li>", response.text)
        self.assertIn('href="/">Clear search', response.text)

    def test_blank_or_missing_query_lists_all_items(self):
        for path in ("/search", "/search?q=", "/search?q=++"):
            with self.subTest(path=path):
                response = self.client.get(path)

                self.assertEqual(response.status_code, 200)
                for item in ITEMS:
                    self.assertIn(f"<li>{item}</li>", response.text)

    def test_unmatched_query_displays_empty_state_and_preserves_input(self):
        response = self.client.get("/search", query_string={"q": "router"})

        self.assertEqual(response.status_code, 200)
        self.assertIn("No matching items found.", response.text)
        self.assertIn('value="router"', response.text)
        self.assertNotIn("<li>", response.text)

    def test_query_is_rendered_as_text(self):
        response = self.client.get("/search", query_string={"q": 'A & "B" < C'})

        self.assertEqual(response.status_code, 200)
        self.assertIn('value="A &amp; &#34;B&#34; &lt; C"', response.text)

    def test_stylesheet_is_served(self):
        with self.client.get("/static/inventory.css") as response:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, "text/css")
