import unittest

from app import app, ITEMS


class TestInventorySearchApp(unittest.TestCase):
    def setUp(self):
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_index_returns_all_items(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        for item in ITEMS:
            self.assertIn(item.encode(), response.data)

    def test_search_finds_matching_item(self):
        response = self.client.get("/search?q=server")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Rackmount Server", response.data)

    def test_search_shows_no_results_message_when_no_match(self):
        response = self.client.get("/search?q=does-not-exist")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"No matching items found.", response.data)

    def test_search_preserves_query_in_form(self):
        response = self.client.get("/search?q=patch")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'value="patch"', response.data)


if __name__ == "__main__":
    unittest.main()
