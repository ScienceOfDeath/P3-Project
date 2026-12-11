import os
import re
import tempfile
import unittest

from app import create_app


class InventoryAppTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "SEED_DATA": True,
                "WTF_CSRF_ENABLED": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        os.close(self.db_fd)
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def _get_csrf_token(self, path="/"):
        resp = self.client.get(path)
        self.assertEqual(resp.status_code, 200)
        match = re.search(
            r'name="csrf_token"\s+value="([^"]+)"', resp.get_data(as_text=True)
        )
        self.assertIsNotNone(match, "CSRF token input not found in page")
        return match.group(1)

    def test_index_shows_seeded_items(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Wireless Mouse", body)
        self.assertIn("Mechanical Keyboard", body)
        self.assertIn("Desk Lamp", body)
        self.assertIn("All Items (6)", body)

    def test_search_matches_name_category_and_description(self):
        # Case-insensitive name match
        resp = self.client.get("/search?q=wireless")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Wireless Mouse", body)
        self.assertNotIn("Desk Lamp", body)
        self.assertIn("1 item found", body)

        # Category match
        resp = self.client.get("/search?q=Furniture")
        body = resp.get_data(as_text=True)
        self.assertIn("Desk Lamp", body)
        self.assertIn("Standing Desk Mat", body)
        self.assertIn("2 items found", body)

        # Description match
        resp = self.client.get("/search?q=HDMI")
        body = resp.get_data(as_text=True)
        self.assertIn("USB-C Hub", body)

    def test_search_empty_and_no_results(self):
        # Empty query returns all items
        resp = self.client.get("/search?q=")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("6 items found", resp.get_data(as_text=True))

        # Non-matching query shows empty state
        resp = self.client.get("/search?q=NonExistentItemXYZ")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("0 items found", body)
        self.assertIn("No items matched", body)

    def test_search_escapes_like_wildcards(self):
        resp = self.client.get("/search?q=%25")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("0 items found", resp.get_data(as_text=True))

        resp = self.client.get("/search?q=_")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("0 items found", resp.get_data(as_text=True))

    def test_add_edit_delete_item_flow(self):
        token = self._get_csrf_token("/")

        # Add item
        resp = self.client.post(
            "/items/add",
            data={
                "csrf_token": token,
                "name": "Monitor Stand",
                "category": "Furniture",
                "quantity": "5",
                "description": "Aluminum riser stand",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Monitor Stand", body)
        self.assertIn("All Items (7)", body)

        # Find the newly created item's edit link
        match = re.search(r'href="/items/(\d+)/edit"', body)
        self.assertIsNotNone(match)
        item_id = int(match.group(1))

        # Edit item
        edit_token = self._get_csrf_token(f"/items/{item_id}/edit")
        resp = self.client.post(
            f"/items/{item_id}/edit",
            data={
                "csrf_token": edit_token,
                "name": "Monitor Stand Pro",
                "category": "Furniture",
                "quantity": "9",
                "description": "Updated riser stand",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Monitor Stand Pro", body)
        self.assertIn("Updated riser stand", body)

        # Delete item
        del_token = self._get_csrf_token("/")
        resp = self.client.post(
            f"/items/{item_id}/delete",
            data={"csrf_token": del_token},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertNotIn("Monitor Stand Pro", body)
        self.assertIn("All Items (6)", body)

    def test_validation_rejects_invalid_inputs(self):
        token = self._get_csrf_token("/")

        # Empty name
        resp = self.client.post(
            "/items/add",
            data={"csrf_token": token, "name": "   ", "quantity": "1"},
            follow_redirects=True,
        )
        self.assertIn("Item name is required.", resp.get_data(as_text=True))

        # Negative quantity
        resp = self.client.post(
            "/items/add",
            data={"csrf_token": token, "name": "Valid Name", "quantity": "-3"},
            follow_redirects=True,
        )
        self.assertIn("Quantity must be between 0 and 1,000,000.", resp.get_data(as_text=True))

        # Non-integer quantity
        resp = self.client.post(
            "/items/add",
            data={"csrf_token": token, "name": "Valid Name", "quantity": "abc"},
            follow_redirects=True,
        )
        self.assertIn("Quantity must be a whole number.", resp.get_data(as_text=True))

    def test_security_ssti_xss_sqli_and_csrf(self):
        # SSTI check: {{7*7}} must NOT be evaluated to 49
        resp = self.client.get("/search?q={{7*7}}")
        body = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("{{7*7}}", body)
        self.assertNotIn("49", body)

        # XSS check: script tags must be escaped
        resp = self.client.get("/search?q=<script>alert(1)</script>")
        body = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("<script>alert(1)</script>", body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)

        # SQLi check: injection payload must not return all rows
        resp = self.client.get("/search?q=' OR '1'='1")
        body = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("0 items found", body)

        # CSRF check: POST without token is rejected with 400
        resp = self.client.post("/items/add", data={"name": "Unauthorized", "quantity": "1"})
        self.assertEqual(resp.status_code, 400)

        # Security headers present
        resp = self.client.get("/")
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("Content-Security-Policy", resp.headers)

    def test_404_handling(self):
        resp = self.client.get("/does-not-exist")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("Page Not Found", resp.get_data(as_text=True))

        resp = self.client.get("/items/99999/edit")
        self.assertEqual(resp.status_code, 404)


if __name__ == "__main__":
    unittest.main()
