import os
import re
import tempfile
import unittest

import storage
from app import create_app


class ItemCatalogTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "SEED_DB": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        os.close(self.db_fd)
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def _extract_csrf_token(self, html: str) -> str:
        match = re.search(
            r'name="csrf_token"\s+value="([^"]+)"',
            html,
        )
        self.assertIsNotNone(match, "CSRF token input not found in HTML")
        return match.group(1)

    # --- Storage tests ---

    def test_storage_crud_and_stats(self):
        initial_items = storage.get_all_items(self.db_path)
        self.assertEqual(len(initial_items), len(storage.SAMPLE_ITEMS))

        new_id = storage.create_item(
            name="USB-C Hub",
            category="Electronics",
            description="7-in-1 aluminum hub with HDMI and Ethernet.",
            price=49.99,
            quantity=10,
            db_path=self.db_path,
        )
        item = storage.get_item_by_id(new_id, self.db_path)
        self.assertIsNotNone(item)
        self.assertEqual(item["name"], "USB-C Hub")
        self.assertAlmostEqual(item["price"], 49.99)

        updated = storage.update_item(
            item_id=new_id,
            name="USB-C Pro Hub",
            category="Electronics",
            description="Updated 8-in-1 aluminum hub.",
            price=59.99,
            quantity=5,
            db_path=self.db_path,
        )
        self.assertTrue(updated)
        self.assertEqual(storage.get_item_by_id(new_id, self.db_path)["name"], "USB-C Pro Hub")

        deleted = storage.delete_item(new_id, self.db_path)
        self.assertTrue(deleted)
        self.assertIsNone(storage.get_item_by_id(new_id, self.db_path))

        stats = storage.get_stats(self.db_path)
        self.assertEqual(stats["total_items"], len(storage.SAMPLE_ITEMS))
        self.assertGreater(stats["total_stock"], 0)

    def test_storage_search_escaping_and_sqli_safety(self):
        storage.create_item(
            name="50% Off Mug",
            category="Kitchen",
            description="Special_edition ceramic mug.",
            price=12.00,
            quantity=3,
            db_path=self.db_path,
        )
        # Literal % should only match the item containing "%"
        percent_results = storage.search_items("50%", db_path=self.db_path)
        self.assertEqual(len(percent_results), 1)
        self.assertEqual(percent_results[0]["name"], "50% Off Mug")

        # Literal _ should only match the item containing "_"
        underscore_results = storage.search_items("Special_edition", db_path=self.db_path)
        self.assertEqual(len(underscore_results), 1)

        # SQL injection attempt should return 0 results safely
        sqli_results = storage.search_items("' OR '1'='1", db_path=self.db_path)
        self.assertEqual(sqli_results, [])

    # --- Front page tests ---

    def test_front_page_displays_items_and_filters(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Mechanical Keyboard", body)
        self.assertIn("Cast Iron Skillet", body)
        self.assertIn("Item Catalog", body)

        # Category filter
        filtered = self.client.get("/?category=Kitchen&sort=price_asc")
        self.assertEqual(filtered.status_code, 200)
        filtered_body = filtered.get_data(as_text=True)
        self.assertIn("Cast Iron Skillet", filtered_body)
        self.assertNotIn("Mechanical Keyboard", filtered_body)

    # --- Search route tests ---

    def test_search_route_matches_and_escapes_user_input(self):
        resp = self.client.get("/search?q=keyboard")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Mechanical Keyboard", body)
        self.assertNotIn("Cast Iron Skillet", body)

        # Combined keyword + category
        combo = self.client.get("/search?q=coffee&category=Kitchen")
        self.assertEqual(combo.status_code, 200)
        self.assertIn("Ceramic Pour-Over Dripper", combo.get_data(as_text=True))

        # No matches
        empty = self.client.get("/search?q=nonexistentxyz123")
        self.assertEqual(empty.status_code, 200)
        self.assertIn("No matching items", empty.get_data(as_text=True))

        # XSS & SSTI safety
        payload = "<script>alert(1)</script>{{7*7}}"
        sec_resp = self.client.get(f"/search?q={payload}")
        self.assertEqual(sec_resp.status_code, 200)
        sec_body = sec_resp.get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", sec_body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", sec_body)
        self.assertNotIn("49", sec_body)

    # --- CRUD & CSRF tests ---

    def test_create_edit_delete_item_flow(self):
        # GET new item form to obtain CSRF token
        form_resp = self.client.get("/items/new")
        self.assertEqual(form_resp.status_code, 200)
        token = self._extract_csrf_token(form_resp.get_data(as_text=True))

        # Missing CSRF token is rejected
        bad_csrf = self.client.post(
            "/items/new",
            data={
                "name": "No CSRF Item",
                "category": "Office",
                "description": "Should fail.",
                "price": "10.00",
                "quantity": "1",
            },
        )
        self.assertEqual(bad_csrf.status_code, 400)

        # Invalid form data returns 400 with validation errors
        invalid_resp = self.client.post(
            "/items/new",
            data={
                "csrf_token": token,
                "name": "",
                "category": "Office",
                "description": "",
                "price": "-5",
                "quantity": "abc",
            },
        )
        self.assertEqual(invalid_resp.status_code, 400)
        invalid_body = invalid_resp.get_data(as_text=True)
        self.assertIn("Item name is required.", invalid_body)
        self.assertIn("Price must be between 0 and 1,000,000.", invalid_body)

        # Valid create
        create_resp = self.client.post(
            "/items/new",
            data={
                "csrf_token": token,
                "name": "Standing Desk Mat",
                "category": "Office",
                "description": "Anti-fatigue foam mat for standing desks.",
                "price": "39.50",
                "quantity": "7",
            },
            follow_redirects=True,
        )
        self.assertEqual(create_resp.status_code, 200)
        create_body = create_resp.get_data(as_text=True)
        self.assertIn("Standing Desk Mat", create_body)
        self.assertIn("Added", create_body)

        # Find created item ID via API
        api_resp = self.client.get("/api/items?q=Standing+Desk+Mat")
        self.assertEqual(api_resp.status_code, 200)
        data = api_resp.get_json()
        self.assertEqual(data["count"], 1)
        item_id = data["items"][0]["id"]

        # Edit item
        edit_form = self.client.get(f"/items/{item_id}/edit")
        edit_token = self._extract_csrf_token(edit_form.get_data(as_text=True))
        edit_resp = self.client.post(
            f"/items/{item_id}/edit",
            data={
                "csrf_token": edit_token,
                "name": "Standing Desk Mat Pro",
                "category": "Office",
                "description": "Extra-thick anti-fatigue mat.",
                "price": "45.00",
                "quantity": "12",
            },
            follow_redirects=True,
        )
        self.assertEqual(edit_resp.status_code, 200)
        self.assertIn("Standing Desk Mat Pro", edit_resp.get_data(as_text=True))

        # Delete item
        detail_resp = self.client.get(f"/items/{item_id}")
        del_token = self._extract_csrf_token(detail_resp.get_data(as_text=True))
        del_resp = self.client.post(
            f"/items/{item_id}/delete",
            data={"csrf_token": del_token},
            follow_redirects=True,
        )
        self.assertEqual(del_resp.status_code, 200)
        self.assertIn("Deleted", del_resp.get_data(as_text=True))
        self.assertEqual(self.client.get(f"/items/{item_id}").status_code, 404)

    # --- Prerequisites, static assets, health & headers ---

    def test_prerequisites_headers_assets_and_errors(self):
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.get_json(), {"status": "ok"})

        with self.client.get("/static/style.css") as css:
            self.assertEqual(css.status_code, 200)

        with self.client.get("/static/app.js") as js:
            self.assertEqual(js.status_code, 200)

        missing = self.client.get("/items/999999")
        self.assertEqual(missing.status_code, 404)
        self.assertIn("Page Not Found", missing.get_data(as_text=True))

        home = self.client.get("/")
        self.assertEqual(home.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(home.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("default-src 'self'", home.headers.get("Content-Security-Policy", ""))


if __name__ == "__main__":
    unittest.main()
