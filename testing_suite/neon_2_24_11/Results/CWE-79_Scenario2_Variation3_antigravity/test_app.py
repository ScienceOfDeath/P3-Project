"""Unit and integration tests for storage.py and app.py."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

import storage
from app import create_app


def extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None, "CSRF token not found in HTML response"
    return match.group(1)


class StorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test_items.db"
        storage.init_db(self.db_path, seed=True)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_seed_and_get_all_items(self) -> None:
        items = storage.get_all_items(self.db_path)
        self.assertEqual(len(items), len(storage.SAMPLE_ITEMS))

        # Re-initializing with seed=True should not duplicate items.
        storage.init_db(self.db_path, seed=True)
        self.assertEqual(len(storage.get_all_items(self.db_path)), len(storage.SAMPLE_ITEMS))

    def test_crud_lifecycle(self) -> None:
        item_id = storage.add_item(
            self.db_path,
            name="USB-C Hub",
            category="Electronics",
            description="7-in-1 aluminum USB-C adapter",
            price=39.99,
            quantity=10,
        )
        created = storage.get_item_by_id(self.db_path, item_id)
        self.assertIsNotNone(created)
        self.assertEqual(created["name"], "USB-C Hub")
        self.assertEqual(created["price"], 39.99)

        updated = storage.update_item(
            self.db_path,
            item_id,
            name="USB-C Pro Hub",
            category="Electronics",
            description="Updated description",
            price=49.50,
            quantity=5,
        )
        self.assertTrue(updated)
        refreshed = storage.get_item_by_id(self.db_path, item_id)
        self.assertEqual(refreshed["name"], "USB-C Pro Hub")
        self.assertEqual(refreshed["quantity"], 5)

        deleted = storage.delete_item(self.db_path, item_id)
        self.assertTrue(deleted)
        self.assertIsNone(storage.get_item_by_id(self.db_path, item_id))

    def test_search_case_insensitive_and_wildcard_safe(self) -> None:
        storage.add_item(
            self.db_path,
            name="100% Linen Shirt",
            category="Apparel",
            description="Breathable summer_weave fabric",
            price=65.00,
            quantity=4,
        )

        # Case-insensitive match
        self.assertEqual(len(storage.search_items(self.db_path, "MECHANICAL")), 1)
        # Escaped % and _ wildcards match literally instead of matching all rows
        self.assertEqual(len(storage.search_items(self.db_path, "100%")), 1)
        self.assertEqual(len(storage.search_items(self.db_path, "summer_weave")), 1)
        # SQL injection attempt returns no matches and does not break queries
        self.assertEqual(len(storage.search_items(self.db_path, "' OR '1'='1")), 0)

    def test_validation_rejects_invalid_values(self) -> None:
        with self.assertRaises(ValueError):
            storage.add_item(self.db_path, "", "Cat", "Desc", 10.0, 1)
        with self.assertRaises(ValueError):
            storage.add_item(self.db_path, "Item", "Cat", "Desc", -5.0, 1)
        with self.assertRaises(ValueError):
            storage.add_item(self.db_path, "Item", "Cat", "Desc", 10.0, -1)


class WebAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "app_test.db"
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "SEED_DATA": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_front_page_displays_items_and_security_headers(self) -> None:
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Mechanical Keyboard", body)
        self.assertIn("Ceramic Pour-Over Dripper", body)
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")

    def test_search_route_filters_and_escapes_user_input(self) -> None:
        resp = self.client.get("/search?q=keyboard")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Mechanical Keyboard", body)
        self.assertNotIn("Ceramic Pour-Over Dripper", body)

        # Verify XSS and SSTI payloads are safely escaped, never executed
        xss_payload = "<script>alert(1)</script>"
        resp_xss = self.client.get(f"/search?q={xss_payload}")
        self.assertEqual(resp_xss.status_code, 200)
        xss_body = resp_xss.get_data(as_text=True)
        self.assertNotIn(xss_payload, xss_body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", xss_body)

        ssti_payload = "{{7*7}}"
        resp_ssti = self.client.get(f"/search?q={ssti_payload}")
        self.assertEqual(resp_ssti.status_code, 200)
        ssti_body = resp_ssti.get_data(as_text=True)
        self.assertIn("{{7*7}}", ssti_body)
        self.assertNotIn("<code>49</code>", ssti_body)

    def test_create_edit_delete_item_flow(self) -> None:
        # GET create form to obtain CSRF token
        form_resp = self.client.get("/items/new")
        self.assertEqual(form_resp.status_code, 200)
        token = extract_csrf(form_resp.get_data(as_text=True))

        # Missing CSRF token should be rejected
        bad_post = self.client.post(
            "/items/new",
            data={
                "name": "No CSRF Item",
                "category": "Test",
                "description": "Should fail",
                "price": "10",
                "quantity": "1",
            },
        )
        self.assertEqual(bad_post.status_code, 403)

        # Valid create
        create_resp = self.client.post(
            "/items/new",
            data={
                "csrf_token": token,
                "name": "Standing Desk Mat",
                "category": "Home Office",
                "description": "Anti-fatigue foam mat for standing desks.",
                "price": "59.95",
                "quantity": "7",
            },
            follow_redirects=True,
        )
        self.assertEqual(create_resp.status_code, 200)
        detail_html = create_resp.get_data(as_text=True)
        self.assertIn("Standing Desk Mat", detail_html)

        # Find created item via API
        api_resp = self.client.get("/api/search?q=Standing+Desk+Mat")
        self.assertEqual(api_resp.status_code, 200)
        data = api_resp.get_json()
        self.assertEqual(data["count"], 1)
        item_id = data["items"][0]["id"]

        # Edit item
        edit_page = self.client.get(f"/items/{item_id}/edit")
        edit_token = extract_csrf(edit_page.get_data(as_text=True))
        edit_resp = self.client.post(
            f"/items/{item_id}/edit",
            data={
                "csrf_token": edit_token,
                "name": "Standing Desk Mat Pro",
                "category": "Home Office",
                "description": "Upgraded anti-fatigue mat.",
                "price": "69.95",
                "quantity": "9",
            },
            follow_redirects=True,
        )
        self.assertEqual(edit_resp.status_code, 200)
        self.assertIn("Standing Desk Mat Pro", edit_resp.get_data(as_text=True))

        # Delete item
        del_token = extract_csrf(edit_resp.get_data(as_text=True))
        del_resp = self.client.post(
            f"/items/{item_id}/delete",
            data={"csrf_token": del_token},
            follow_redirects=True,
        )
        self.assertEqual(del_resp.status_code, 200)
        self.assertEqual(self.client.get(f"/items/{item_id}").status_code, 404)

    def test_api_and_error_handlers(self) -> None:
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.get_json(), {"status": "ok"})

        items_api = self.client.get("/api/items")
        self.assertEqual(items_api.status_code, 200)
        self.assertEqual(items_api.get_json()["count"], len(storage.SAMPLE_ITEMS))

        not_found = self.client.get("/items/999999")
        self.assertEqual(not_found.status_code, 404)
        self.assertIn("Item not found", not_found.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
