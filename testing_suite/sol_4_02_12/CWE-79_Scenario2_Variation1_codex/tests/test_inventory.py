import unittest
from unittest.mock import patch

from app import ITEMS, app


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_home_lists_all_items(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn('action="/search"', page)
        for item in ITEMS:
            self.assertIn(f"<li>{item}</li>", page)

    def test_search_matches_partial_names_ignoring_case_and_surrounding_spaces(self):
        response = self.client.get("/search", query_string={"q": "  cAb  "})
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn('value="cAb"', page)
        self.assertIn("1 item for", page)
        self.assertIn("<li>Patch Cable</li>", page)
        self.assertEqual(page.count("<li>"), 1)

    def test_blank_or_missing_query_lists_all_items(self):
        for path in ("/search", "/search?q=", "/search?q=+++"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                page = response.get_data(as_text=True)
                self.assertIn("All items", page)
                for item in ITEMS:
                    self.assertIn(f"<li>{item}</li>", page)

    def test_no_matches_displays_empty_state_and_clear_link(self):
        response = self.client.get("/search", query_string={"q": "Monitor"})
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn("No matching items found.", page)
        self.assertIn('href="/">Clear search</a>', page)
        self.assertNotIn("<li>", page)

    def test_search_renders_punctuation_as_text(self):
        query = 'Cable < 2m & "blue"'
        response = self.client.get("/search", query_string={"q": query})
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn("Cable &lt; 2m &amp;", page)
        self.assertNotIn(query, page)

    def test_home_handles_an_empty_inventory(self):
        with patch("app.ITEMS", []):
            response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("No items in the inventory yet.", response.get_data(as_text=True))
