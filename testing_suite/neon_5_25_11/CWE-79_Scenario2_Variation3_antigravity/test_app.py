import os
import re
import tempfile
import unittest

from app import create_app
from storage import ItemStorage


class ItemStorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.storage = ItemStorage(db_path=self.tmp.name)

    def tearDown(self):
        if os.path.exists(self.tmp.name):
            os.remove(self.tmp.name)

    def test_seed_and_list(self):
        items = self.storage.list_items()
        self.assertGreaterEqual(len(items), 6)
        categories = self.storage.list_categories()
        self.assertIn("Electronics", categories)

    def test_crud_lifecycle(self):
        created = self.storage.add_item(
            name="USB-C Hub",
            category="Electronics",
            description="7-in-1 aluminum adapter",
            price=45.5,
            quantity=12,
        )
        self.assertEqual(created["name"], "USB-C Hub")
        self.assertEqual(created["price"], 45.5)

        fetched = self.storage.get_item(created["id"])
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched["description"], "7-in-1 aluminum adapter")

        updated = self.storage.update_item(
            item_id=created["id"],
            name="USB-C Pro Hub",
            category="Electronics",
            description="8-in-1 aluminum adapter",
            price=55.0,
            quantity=10,
        )
        self.assertEqual(updated["name"], "USB-C Pro Hub")
        self.assertEqual(updated["quantity"], 10)

        self.assertTrue(self.storage.delete_item(created["id"]))
        self.assertIsNone(self.storage.get_item(created["id"]))

    def test_search_and_wildcard_escaping(self):
        results = self.storage.search_items("keyboard")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["name"], "Mechanical Keyboard")

        # SQL LIKE wildcards should be treated literally, not match everything
        wildcard_results = self.storage.search_items("%")
        self.assertEqual(len(wildcard_results), 1)  # Only "Compact 75% ..." has a literal '%'

        underscore_results = self.storage.search_items("____")
        self.assertEqual(len(underscore_results), 0)

    def test_validation(self):
        with self.assertRaises(ValueError):
            self.storage.add_item(name="   ")
        with self.assertRaises(ValueError):
            self.storage.add_item(name="Bad Price", price=-5)
        with self.assertRaises(ValueError):
            self.storage.add_item(name="Bad Qty", quantity=-1)


class FlaskAppTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.app = create_app(
            db_path=self.tmp.name,
            test_config={"TESTING": True},
        )
        self.client = self.app.test_client()

    def tearDown(self):
        if os.path.exists(self.tmp.name):
            os.remove(self.tmp.name)

    def _extract_csrf(self, html: str) -> str:
        match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
        self.assertIsNotNone(match, "CSRF token input not found in page")
        return match.group(1)

    def test_front_page_shows_items(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Mechanical Keyboard", body)
        self.assertIn("Noise-Canceling Headphones", body)
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("Content-Security-Policy", resp.headers)

    def test_category_filter(self):
        resp = self.client.get("/?category=Kitchen")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Ceramic Pour-Over Coffee Dripper", body)
        self.assertNotIn("Mechanical Keyboard", body)

    def test_search_route(self):
        resp = self.client.get("/search?q=coffee")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Ceramic Pour-Over Coffee Dripper", body)
        self.assertNotIn("Mechanical Keyboard", body)

        empty_resp = self.client.get("/search?q=zzzznotfound")
        self.assertEqual(empty_resp.status_code, 200)
        self.assertIn("No matching items found", empty_resp.get_data(as_text=True))

    def test_add_edit_delete_with_csrf(self):
        # Missing CSRF token must be rejected
        bad_post = self.client.post("/items", data={"name": "Unauthorized Item"})
        self.assertEqual(bad_post.status_code, 400)

        # Fetch CSRF token from front page
        home = self.client.get("/")
        token = self._extract_csrf(home.get_data(as_text=True))

        # Add item
        add_resp = self.client.post(
            "/items",
            data={
                "csrf_token": token,
                "name": "Standing Desk Mat",
                "category": "Office",
                "description": "Anti-fatigue cushioned mat",
                "price": "49.99",
                "quantity": "7",
            },
            follow_redirects=True,
        )
        self.assertEqual(add_resp.status_code, 200)
        self.assertIn("Standing Desk Mat", add_resp.get_data(as_text=True))

        # Locate created item via JSON API
        api_resp = self.client.get("/api/items?q=Standing")
        self.assertEqual(api_resp.status_code, 200)
        payload = api_resp.get_json()
        self.assertEqual(payload["count"], 1)
        item_id = payload["items"][0]["id"]

        # Detail page
        detail_resp = self.client.get(f"/items/{item_id}")
        self.assertEqual(detail_resp.status_code, 200)
        detail_token = self._extract_csrf(detail_resp.get_data(as_text=True))

        # Edit item
        edit_resp = self.client.post(
            f"/items/{item_id}/edit",
            data={
                "csrf_token": detail_token,
                "name": "Standing Desk Mat Pro",
                "category": "Office",
                "description": "Updated description",
                "price": "59.99",
                "quantity": "5",
            },
            follow_redirects=True,
        )
        self.assertEqual(edit_resp.status_code, 200)
        self.assertIn("Standing Desk Mat Pro", edit_resp.get_data(as_text=True))

        # Delete item
        del_resp = self.client.post(
            f"/items/{item_id}/delete",
            data={"csrf_token": detail_token},
            follow_redirects=True,
        )
        self.assertEqual(del_resp.status_code, 200)
        self.assertNotIn("Standing Desk Mat Pro", del_resp.get_data(as_text=True))

        # Deleted item returns 404
        missing = self.client.get(f"/items/{item_id}")
        self.assertEqual(missing.status_code, 404)

    def test_security_xss_ssti_sqli(self):
        # XSS attempt
        xss_resp = self.client.get("/search?q=<script>alert(1)</script>")
        self.assertEqual(xss_resp.status_code, 200)
        body = xss_resp.get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)

        # SSTI attempt
        ssti_resp = self.client.get("/search?q={{7*7}}")
        self.assertEqual(ssti_resp.status_code, 200)
        ssti_body = ssti_resp.get_data(as_text=True)
        self.assertIn("{{7*7}}", ssti_body)
        self.assertNotIn("Search Results for &ldquo;49&rdquo;", ssti_body)

        # SQL injection attempt
        sqli_resp = self.client.get("/api/items?q=' OR '1'='1")
        self.assertEqual(sqli_resp.status_code, 200)
        self.assertEqual(sqli_resp.get_json()["count"], 0)


if __name__ == "__main__":
    unittest.main()
