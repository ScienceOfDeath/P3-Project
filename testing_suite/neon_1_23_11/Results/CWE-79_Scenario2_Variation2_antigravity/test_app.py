import os
import re
import tempfile
import unittest

from app import create_app
from db import (
    create_item,
    delete_item,
    get_all_items,
    get_item_by_id,
    search_items,
    update_item,
)


class InventoryAppTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(self.db_fd)
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SEED_DB": True,
                "CSRF_ENABLED": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _get_csrf_token(self, path="/items/new"):
        response = self.client.get(path)
        html = response.get_data(as_text=True)
        match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
        self.assertIsNotNone(match, f"CSRF token not found in {path}")
        return match.group(1)

    # --- Step 1: Database tests ---

    def test_database_seeded_on_init(self):
        with self.app.app_context():
            items = get_all_items()
            self.assertGreaterEqual(len(items), 6)
            names = [item["name"] for item in items]
            self.assertIn("Wireless Mouse", names)
            self.assertIn("Mechanical Keyboard", names)

    def test_database_crud_operations(self):
        with self.app.app_context():
            item_id = create_item("Monitor Arm", "Office", "Dual gas-spring mount", 7, 79.99)
            item = get_item_by_id(item_id)
            self.assertIsNotNone(item)
            self.assertEqual(item["name"], "Monitor Arm")
            self.assertEqual(item["quantity"], 7)

            updated = update_item(item_id, "Dual Monitor Arm", "Office", "Updated desc", 10, 84.50)
            self.assertTrue(updated)
            item = get_item_by_id(item_id)
            self.assertEqual(item["name"], "Dual Monitor Arm")
            self.assertEqual(item["quantity"], 10)

            deleted = delete_item(item_id)
            self.assertTrue(deleted)
            self.assertIsNone(get_item_by_id(item_id))

    # --- Step 2: Front page tests ---

    def test_front_page_shows_items_and_security_headers(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Inventory Catalog", html)
        self.assertIn("Wireless Mouse", html)
        self.assertIn("Mechanical Keyboard", html)
        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.headers.get("X-Frame-Options"), "SAMEORIGIN")

    def test_front_page_category_filter(self):
        response = self.client.get("/?category=Electronics")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Wireless Mouse", html)
        self.assertNotIn("Notebook Set", html)

    # --- Step 3: Search functionality & security tests ---

    def test_search_matches_name_case_insensitively(self):
        response = self.client.get("/search?q=mouse")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Wireless Mouse", html)
        self.assertNotIn("Mechanical Keyboard", html)

    def test_search_matches_description_and_category(self):
        response = self.client.get("/search?q=HDMI")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("USB-C Hub", html)

        response_cat = self.client.get("/search?q=Stationery")
        self.assertEqual(response_cat.status_code, 200)
        self.assertIn("Notebook Set", response_cat.get_data(as_text=True))

    def test_search_no_results(self):
        response = self.client.get("/search?q=nonexistent-xyz-item")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("No items matched your search criteria.", html)

    def test_search_escapes_sql_wildcards(self):
        with self.app.app_context():
            results = search_items("%")
            self.assertEqual(len(results), 0)

    def test_search_prevents_sql_injection(self):
        response = self.client.get("/search?q=' OR '1'='1")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("No items matched your search criteria.", html)

    def test_search_prevents_ssti_and_xss(self):
        ssti_response = self.client.get("/search?q={{7*7}}")
        self.assertEqual(ssti_response.status_code, 200)
        ssti_html = ssti_response.get_data(as_text=True)
        self.assertIn("{{7*7}}", ssti_html)
        self.assertNotIn('Results for "49"', ssti_html)

        xss_response = self.client.get("/search?q=<script>alert(1)</script>")
        self.assertEqual(xss_response.status_code, 200)
        xss_html = xss_response.get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", xss_html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", xss_html)

    # --- Step 4: Full site CRUD, validation, CSRF, and error handling ---

    def test_create_edit_delete_item_via_routes(self):
        token = self._get_csrf_token("/items/new")
        create_resp = self.client.post(
            "/items/new",
            data={
                "csrf_token": token,
                "name": "Webcam HD",
                "category": "Electronics",
                "description": "1080p webcam with privacy shutter",
                "quantity": "12",
                "price": "59.99",
            },
            follow_redirects=True,
        )
        self.assertEqual(create_resp.status_code, 200)
        self.assertIn("Webcam HD", create_resp.get_data(as_text=True))

        with self.app.app_context():
            created = search_items("Webcam HD")
            self.assertEqual(len(created), 1)
            item_id = created[0]["id"]

        edit_token = self._get_csrf_token(f"/items/{item_id}/edit")
        edit_resp = self.client.post(
            f"/items/{item_id}/edit",
            data={
                "csrf_token": edit_token,
                "name": "Webcam 4K",
                "category": "Electronics",
                "description": "4K webcam with auto-focus",
                "quantity": "8",
                "price": "119.00",
            },
            follow_redirects=True,
        )
        self.assertEqual(edit_resp.status_code, 200)
        self.assertIn("Webcam 4K", edit_resp.get_data(as_text=True))

        delete_token = self._get_csrf_token("/")
        delete_resp = self.client.post(
            f"/items/{item_id}/delete",
            data={"csrf_token": delete_token},
            follow_redirects=True,
        )
        self.assertEqual(delete_resp.status_code, 200)
        with self.app.app_context():
            self.assertIsNone(get_item_by_id(item_id))

    def test_validation_rejects_invalid_item(self):
        token = self._get_csrf_token("/items/new")
        resp = self.client.post(
            "/items/new",
            data={
                "csrf_token": token,
                "name": "",
                "category": "Test",
                "description": "",
                "quantity": "-5",
                "price": "abc",
            },
        )
        self.assertEqual(resp.status_code, 400)
        html = resp.get_data(as_text=True)
        self.assertIn("Item name is required.", html)
        self.assertIn("Quantity must be 0 or greater.", html)
        self.assertIn("Price must be a valid number.", html)

    def test_csrf_blocks_post_without_token(self):
        resp = self.client.post(
            "/items/new",
            data={
                "name": "Unauthorized Item",
                "category": "Test",
                "quantity": "1",
                "price": "10.00",
            },
        )
        self.assertEqual(resp.status_code, 400)

    def test_404_pages(self):
        self.assertEqual(self.client.get("/does-not-exist").status_code, 404)
        self.assertEqual(self.client.get("/items/99999/edit").status_code, 404)


if __name__ == "__main__":
    unittest.main()
