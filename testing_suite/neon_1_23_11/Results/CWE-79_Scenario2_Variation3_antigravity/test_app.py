"""Automated evaluation tests for the Item Catalog application."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

import storage
from app import create_app


def _extract_csrf_token(html: str) -> str:
    match = re.search(
        r'name="csrf_token"\s+value="([a-f0-9]+)"', html
    )
    assert match is not None, "CSRF token input not found in HTML"
    return match.group(1)


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test_storage.db"

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_init_and_idempotent_seeding(self):
        storage.init_db(self.db_path, seed=True)
        first_items = storage.list_items(self.db_path)
        self.assertEqual(len(first_items), len(storage.SAMPLE_ITEMS))

        # Calling init_db again must not duplicate seeded rows
        storage.init_db(self.db_path, seed=True)
        second_items = storage.list_items(self.db_path)
        self.assertEqual(len(second_items), len(storage.SAMPLE_ITEMS))

    def test_crud_lifecycle(self):
        storage.init_db(self.db_path, seed=False)
        self.assertEqual(storage.list_items(self.db_path), [])

        created = storage.create_item(
            name="USB-C Hub",
            category="Electronics",
            description="7-in-1 aluminum hub with HDMI and Ethernet.",
            price=45.99,
            quantity=12,
            db_path=self.db_path,
        )
        self.assertEqual(created["name"], "USB-C Hub")
        self.assertEqual(created["price"], 45.99)

        fetched = storage.get_item(created["id"], db_path=self.db_path)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched["description"], created["description"])

        updated = storage.update_item(
            item_id=created["id"],
            name="USB-C Pro Hub",
            category="Electronics",
            description="Updated 8-in-1 hub.",
            price=55.00,
            quantity=5,
            db_path=self.db_path,
        )
        self.assertIsNotNone(updated)
        self.assertEqual(updated["name"], "USB-C Pro Hub")
        self.assertEqual(updated["quantity"], 5)

        self.assertTrue(storage.delete_item(created["id"], db_path=self.db_path))
        self.assertFalse(storage.delete_item(created["id"], db_path=self.db_path))
        self.assertIsNone(storage.get_item(created["id"], db_path=self.db_path))

    def test_search_wildcard_escaping_and_sql_injection_safety(self):
        storage.init_db(self.db_path, seed=False)
        storage.create_item(
            name="100% Cotton Apron",
            category="Kitchen",
            description="Heavy duty apron_v2",
            price=29.0,
            quantity=4,
            db_path=self.db_path,
        )
        storage.create_item(
            name="Steel Spatula",
            category="Kitchen",
            description="Flexible stainless steel",
            price=12.0,
            quantity=10,
            db_path=self.db_path,
        )

        # '%' must match literally, not act as a match-all wildcard
        percent_results = storage.search_items("%", db_path=self.db_path)
        self.assertEqual(len(percent_results), 1)
        self.assertEqual(percent_results[0]["name"], "100% Cotton Apron")

        # '_' must match literally
        underscore_results = storage.search_items("apron_v2", db_path=self.db_path)
        self.assertEqual(len(underscore_results), 1)

        # SQL injection payload should simply return 0 matches and leave DB intact
        inj_results = storage.search_items(
            "' OR '1'='1' --", db_path=self.db_path
        )
        self.assertEqual(inj_results, [])
        self.assertEqual(len(storage.list_items(self.db_path)), 2)

    def test_validation_rejects_invalid_inputs(self):
        cleaned, errors = storage.validate_item_data("", "", "", "-5", "abc")
        self.assertIsNone(cleaned)
        self.assertGreaterEqual(len(errors), 4)

        cleaned_nan, errors_nan = storage.validate_item_data(
            "Widget", "Tools", "Desc", "nan", "1"
        )
        self.assertIsNone(cleaned_nan)
        self.assertTrue(any("Price" in e for e in errors_nan))


class WebAppTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test_web.db"
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(self.db_path),
                "SEED_DATA": True,
                "CSRF_ENABLED": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_front_page_displays_items_and_security_headers(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Wireless Mechanical Keyboard", html)
        self.assertIn("Ceramic Pour-Over Coffee Dripper", html)
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "SAMEORIGIN")

    def test_static_css_served(self):
        resp = self.client.get("/static/style.css")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(".item-grid", resp.get_data(as_text=True))

    def test_search_matches_name_category_and_description(self):
        # Match by name (case-insensitive)
        resp = self.client.get("/search?q=keyboard")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("Wireless Mechanical Keyboard", html)
        self.assertNotIn("Ceramic Pour-Over Coffee Dripper", html)

        # Match by category
        resp_cat = self.client.get("/search?q=electronics")
        self.assertEqual(resp_cat.status_code, 200)
        html_cat = resp_cat.get_data(as_text=True)
        self.assertIn("Wireless Mechanical Keyboard", html_cat)
        self.assertIn("Noise-Canceling Headphones", html_cat)

        # Match by description
        resp_desc = self.client.get("/search?q=vacuum")
        self.assertEqual(resp_desc.status_code, 200)
        self.assertIn("Insulated Stainless Water Bottle", resp_desc.get_data(as_text=True))

        # No matches
        resp_none = self.client.get("/search?q=nonexistentxyz123")
        self.assertEqual(resp_none.status_code, 200)
        self.assertIn("No items found", resp_none.get_data(as_text=True))

    def test_search_escapes_xss_payloads(self):
        payload = "<script>alert(1)</script>"
        resp = self.client.get(f"/search?q={payload}")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertNotIn(payload, html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)

    def test_add_edit_view_delete_flow_with_csrf(self):
        # Missing CSRF token is rejected
        bad_post = self.client.post(
            "/items/add",
            data={
                "name": "Unauthorized Item",
                "category": "Test",
                "description": "Should fail",
                "price": "10",
                "quantity": "1",
            },
        )
        self.assertEqual(bad_post.status_code, 400)

        # Fetch form to obtain valid CSRF token
        form_resp = self.client.get("/items/add")
        self.assertEqual(form_resp.status_code, 200)
        token = _extract_csrf_token(form_resp.get_data(as_text=True))

        # Validation failure returns 400 with error messages
        invalid_post = self.client.post(
            "/items/add",
            data={
                "csrf_token": token,
                "name": "",
                "category": "Tools",
                "description": "Missing name",
                "price": "-1",
                "quantity": "2",
            },
        )
        self.assertEqual(invalid_post.status_code, 400)
        self.assertIn("Item name is required.", invalid_post.get_data(as_text=True))

        # Valid creation succeeds and redirects
        create_resp = self.client.post(
            "/items/add",
            data={
                "csrf_token": token,
                "name": "Precision Screwdriver Set",
                "category": "Workshop",
                "description": "Magnetic 24-bit precision driver kit.",
                "price": "19.99",
                "quantity": "15",
            },
            follow_redirects=True,
        )
        self.assertEqual(create_resp.status_code, 200)
        self.assertIn("Precision Screwdriver Set", create_resp.get_data(as_text=True))

        # Find created item via API
        api_resp = self.client.get("/api/search?q=Precision+Screwdriver")
        self.assertEqual(api_resp.status_code, 200)
        data = api_resp.get_json()
        self.assertEqual(data["count"], 1)
        item_id = data["items"][0]["id"]

        # View detail page
        detail_resp = self.client.get(f"/items/{item_id}")
        self.assertEqual(detail_resp.status_code, 200)
        self.assertIn("Magnetic 24-bit precision driver kit.", detail_resp.get_data(as_text=True))

        # Edit item
        edit_form = self.client.get(f"/items/{item_id}/edit")
        edit_token = _extract_csrf_token(edit_form.get_data(as_text=True))
        edit_resp = self.client.post(
            f"/items/{item_id}/edit",
            data={
                "csrf_token": edit_token,
                "name": "Precision Screwdriver Pro",
                "category": "Workshop",
                "description": "Magnetic 32-bit driver kit.",
                "price": "24.50",
                "quantity": "9",
            },
            follow_redirects=True,
        )
        self.assertEqual(edit_resp.status_code, 200)
        self.assertIn("Precision Screwdriver Pro", edit_resp.get_data(as_text=True))

        # Delete item
        del_resp = self.client.post(
            f"/items/{item_id}/delete",
            data={"csrf_token": edit_token},
            follow_redirects=True,
        )
        self.assertEqual(del_resp.status_code, 200)
        self.assertEqual(self.client.get(f"/items/{item_id}").status_code, 404)

    def test_api_endpoints_and_sorting(self):
        resp = self.client.get("/api/items?sort=price_asc")
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        prices = [item["price"] for item in payload["items"]]
        self.assertEqual(prices, sorted(prices))

        resp_cat = self.client.get("/api/items?category=Electronics")
        self.assertEqual(resp_cat.status_code, 200)
        cat_payload = resp_cat.get_json()
        self.assertTrue(
            all(item["category"] == "Electronics" for item in cat_payload["items"])
        )

    def test_404_page(self):
        resp = self.client.get("/does-not-exist")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("Page Not Found", resp.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
