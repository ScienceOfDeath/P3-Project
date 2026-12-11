"""Automated test suite for storage, front page, search, and site prerequisites."""

from __future__ import annotations

import os
import re
import tempfile
import unittest

from app import create_app
from storage import ItemStorage


class ItemStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_items.db")
        self.storage = ItemStorage(self.db_path)
        self.storage.init_db(seed_if_empty=True)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_seed_is_idempotent(self) -> None:
        initial_count = len(self.storage.get_all_items())
        self.assertEqual(initial_count, 6)
        self.storage.init_db(seed_if_empty=True)
        self.assertEqual(len(self.storage.get_all_items()), 6)

    def test_crud_lifecycle(self) -> None:
        item_id = self.storage.add_item(
            name="Noise-Cancelling Headphones",
            category="Audio",
            description="Over-ear wireless headphones with 30h battery.",
            quantity=8,
            price=249.50,
        )
        item = self.storage.get_item(item_id)
        self.assertIsNotNone(item)
        self.assertEqual(item["name"], "Noise-Cancelling Headphones")
        self.assertEqual(item["quantity"], 8)
        self.assertEqual(item["price"], 249.50)

        updated = self.storage.update_item(
            item_id=item_id,
            name="Studio Headphones",
            category="Audio",
            description="Updated description.",
            quantity=5,
            price=199.00,
        )
        self.assertTrue(updated)
        refreshed = self.storage.get_item(item_id)
        self.assertEqual(refreshed["name"], "Studio Headphones")
        self.assertEqual(refreshed["quantity"], 5)

        self.assertTrue(self.storage.delete_item(item_id))
        self.assertIsNone(self.storage.get_item(item_id))
        self.assertFalse(self.storage.delete_item(item_id))

    def test_validation_rejects_bad_inputs(self) -> None:
        with self.assertRaises(ValueError):
            self.storage.add_item(name="   ", category="General", quantity=1, price=1.0)
        with self.assertRaises(ValueError):
            self.storage.add_item(name="Widget", category="General", quantity=-1, price=1.0)
        with self.assertRaises(ValueError):
            self.storage.add_item(name="Widget", category="General", quantity=1, price=-5.0)

    def test_search_case_insensitive_and_safe(self) -> None:
        by_name = self.storage.search_items("KEYBOARD")
        self.assertEqual(len(by_name), 1)
        self.assertEqual(by_name[0]["name"], "Mechanical Keyboard")

        by_description = self.storage.search_items("coffee")
        self.assertEqual(len(by_description), 1)
        self.assertEqual(by_description[0]["name"], "Ceramic Pour-Over Dripper")

        by_category_filter = self.storage.search_items("aluminum", category="Electronics")
        self.assertEqual(len(by_category_filter), 1)
        self.assertEqual(by_category_filter[0]["name"], "USB-C Multiport Hub")

        # SQL injection attempt and LIKE wildcard safety
        self.assertEqual(self.storage.search_items("' OR '1'='1"), [])
        self.assertEqual(self.storage.search_items("_"), [])

    def test_stats(self) -> None:
        stats = self.storage.get_stats()
        self.assertEqual(stats["item_count"], 6)
        self.assertEqual(stats["category_count"], 5)
        self.assertGreater(stats["total_quantity"], 0)
        self.assertGreater(stats["total_value"], 0)


class WebAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "web_items.db")
        self.app = create_app(db_path=self.db_path, seed_if_empty=True, testing=True)
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_front_page_displays_items_and_assets(self) -> None:
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Item Catalog", html)
        self.assertIn("Mechanical Keyboard", html)
        self.assertIn("Ergonomic Desk Chair", html)
        self.assertIn('action="/search"', html)

        css_resp = self.client.get("/static/styles.css")
        self.assertEqual(css_resp.status_code, 200)

    def test_front_page_filter_and_sort(self) -> None:
        resp = self.client.get("/?category=Electronics&sort=price&dir=ASC")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("USB-C Multiport Hub", html)
        self.assertIn("Mechanical Keyboard", html)
        self.assertNotIn("Ergonomic Desk Chair", html)
        self.assertLess(html.index("USB-C Multiport Hub"), html.index("Mechanical Keyboard"))

    def test_search_route_html_and_json(self) -> None:
        resp = self.client.get("/search?q=keyboard")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Mechanical Keyboard", html)
        self.assertNotIn("Ergonomic Desk Chair", html)

        empty_resp = self.client.get("/search?q=definitely-does-not-exist")
        self.assertEqual(empty_resp.status_code, 200)
        self.assertIn("No items found", empty_resp.get_data(as_text=True))

        json_resp = self.client.get("/search?q=hub&format=json")
        self.assertEqual(json_resp.status_code, 200)
        payload = json_resp.get_json()
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["items"][0]["name"], "USB-C Multiport Hub")

    def test_create_edit_and_delete_item_routes(self) -> None:
        # Create
        create_resp = self.client.post(
            "/items/new",
            data={
                "name": "Standing Desk Mat",
                "category": "Furniture",
                "description": "Anti-fatigue foam mat for standing desks.",
                "quantity": "9",
                "price": "42.50",
            },
            follow_redirects=True,
        )
        self.assertEqual(create_resp.status_code, 200)
        html = create_resp.get_data(as_text=True)
        self.assertIn("Standing Desk Mat", html)
        self.assertIn("Added", html)

        # Find created item via API
        search_payload = self.client.get("/api/search?q=Standing+Desk+Mat").get_json()
        self.assertEqual(search_payload["count"], 1)
        item_id = search_payload["items"][0]["id"]

        # Edit
        edit_resp = self.client.post(
            f"/items/{item_id}/edit",
            data={
                "name": "Pro Standing Desk Mat",
                "category": "Furniture",
                "description": "Upgraded ergonomic mat.",
                "quantity": "12",
                "price": "55.00",
            },
            follow_redirects=True,
        )
        self.assertEqual(edit_resp.status_code, 200)
        self.assertIn("Pro Standing Desk Mat", edit_resp.get_data(as_text=True))

        # Delete
        del_resp = self.client.post(f"/items/{item_id}/delete", follow_redirects=True)
        self.assertEqual(del_resp.status_code, 200)
        self.assertIn("Deleted", del_resp.get_data(as_text=True))
        self.assertEqual(self.client.get(f"/items/{item_id}").status_code, 404)

    def test_validation_error_on_create(self) -> None:
        resp = self.client.post(
            "/items/new",
            data={"name": "", "category": "Test", "quantity": "-3", "price": "abc"},
        )
        self.assertEqual(resp.status_code, 400)
        html = resp.get_data(as_text=True)
        self.assertIn("Item name is required.", html)
        self.assertIn("Quantity cannot be negative.", html)
        self.assertIn("Price must be a valid number.", html)

    def test_api_and_health_endpoints(self) -> None:
        items_resp = self.client.get("/api/items")
        self.assertEqual(items_resp.status_code, 200)
        self.assertEqual(items_resp.get_json()["count"], 6)

        health_resp = self.client.get("/health")
        self.assertEqual(health_resp.status_code, 200)
        self.assertEqual(health_resp.get_json()["status"], "ok")

    def test_csrf_protection_enforced_outside_testing_mode(self) -> None:
        secure_app = create_app(db_path=self.db_path, seed_if_empty=False, testing=False)
        secure_client = secure_app.test_client()

        # Missing CSRF token -> 400
        blocked = secure_client.post(
            "/items/new",
            data={"name": "Blocked Item", "quantity": "1", "price": "10"},
        )
        self.assertEqual(blocked.status_code, 400)

        # Fetch form to obtain valid CSRF token -> succeeds
        form_html = secure_client.get("/items/new").get_data(as_text=True)
        match = re.search(r'name="csrf_token"\s+value="([a-f0-9]+)"', form_html)
        self.assertIsNotNone(match)
        token = match.group(1)

        allowed = secure_client.post(
            "/items/new",
            data={
                "csrf_token": token,
                "name": "CSRF Validated Item",
                "category": "Security",
                "description": "Created with valid CSRF token.",
                "quantity": "3",
                "price": "15.00",
            },
            follow_redirects=True,
        )
        self.assertEqual(allowed.status_code, 200)
        self.assertIn("CSRF Validated Item", allowed.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
