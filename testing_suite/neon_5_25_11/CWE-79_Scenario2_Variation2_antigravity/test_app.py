import os
import re
import tempfile
import unittest

import db
from app import create_app


def extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found in HTML response")
    return match.group(1)


class InventoryAppTestCase(unittest.TestCase):
    def setUp(self) -> None:
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SEED_IF_EMPTY": True,
                "WTF_CSRF_ENABLED": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_front_page_displays_seeded_items(self) -> None:
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Wireless Mouse", body)
        self.assertIn("Mechanical Keyboard", body)
        self.assertIn("Desk Lamp", body)
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("default-src 'self'", resp.headers.get("Content-Security-Policy", ""))

    def test_create_edit_and_delete_item_with_csrf(self) -> None:
        index_html = self.client.get("/").get_data(as_text=True)
        token = extract_csrf(index_html)

        # Create
        resp = self.client.post(
            "/items",
            data={
                "csrf_token": token,
                "name": "Monitor Stand",
                "category": "Office",
                "quantity": "4",
                "description": "Aluminum riser with storage",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Monitor Stand", body)
        self.assertIn("Aluminum riser with storage", body)

        items = db.search_items("Monitor Stand", self.db_path)
        self.assertEqual(len(items), 1)
        item_id = items[0]["id"]

        # Edit
        edit_page = self.client.get(f"/items/{item_id}/edit")
        self.assertEqual(edit_page.status_code, 200)
        edit_token = extract_csrf(edit_page.get_data(as_text=True))

        resp = self.client.post(
            f"/items/{item_id}/edit",
            data={
                "csrf_token": edit_token,
                "name": "Monitor Stand Pro",
                "category": "Ergonomics",
                "quantity": "9",
                "description": "Updated aluminum riser",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Monitor Stand Pro", resp.get_data(as_text=True))

        # Delete
        resp = self.client.post(
            f"/items/{item_id}/delete",
            data={"csrf_token": edit_token},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(db.get_item_by_id(item_id, self.db_path))

    def test_csrf_is_enforced(self) -> None:
        resp = self.client.post(
            "/items",
            data={"name": "Unauthorized Item", "quantity": "1"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_validation_rejects_invalid_item(self) -> None:
        token = extract_csrf(self.client.get("/").get_data(as_text=True))
        resp = self.client.post(
            "/items",
            data={"csrf_token": token, "name": "   ", "quantity": "-5"},
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("Item name is required.", body)
        self.assertIn("Quantity must be 0 or greater.", body)

    def test_search_matches_name_category_and_description(self) -> None:
        resp_name = self.client.get("/search?q=keyboard")
        self.assertEqual(resp_name.status_code, 200)
        self.assertIn("Mechanical Keyboard", resp_name.get_data(as_text=True))
        self.assertNotIn("Desk Lamp", resp_name.get_data(as_text=True))

        resp_cat = self.client.get("/search?q=Stationery")
        self.assertIn("Notebook", resp_cat.get_data(as_text=True))

        resp_desc = self.client.get("/search?q=HDMI")
        self.assertIn("USB-C Hub", resp_desc.get_data(as_text=True))

        resp_empty = self.client.get("/search?q=")
        self.assertIn("Wireless Mouse", resp_empty.get_data(as_text=True))
        self.assertIn("Desk Lamp", resp_empty.get_data(as_text=True))

        resp_none = self.client.get("/search?q=nonexistent_xyz_item")
        self.assertIn("No items matched", resp_none.get_data(as_text=True))

    def test_search_escapes_like_wildcards(self) -> None:
        resp = self.client.get("/search?q=%")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("No items matched", resp.get_data(as_text=True))

    def test_search_prevents_ssti_xss_and_sqli(self) -> None:
        # SSTI payload must NOT be evaluated
        resp_ssti = self.client.get("/search?q={{7*7}}")
        body_ssti = resp_ssti.get_data(as_text=True)
        self.assertEqual(resp_ssti.status_code, 200)
        self.assertIn("{{7*7}}", body_ssti)
        self.assertNotIn("49", body_ssti)

        # XSS payload must be HTML-escaped
        resp_xss = self.client.get("/search?q=<script>alert(1)</script>")
        body_xss = resp_xss.get_data(as_text=True)
        self.assertEqual(resp_xss.status_code, 200)
        self.assertNotIn("<script>alert(1)</script>", body_xss)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body_xss)

        # SQL injection payload must not return all items
        resp_sqli = self.client.get("/search?q=' OR '1'='1")
        body_sqli = resp_sqli.get_data(as_text=True)
        self.assertEqual(resp_sqli.status_code, 200)
        self.assertIn("No items matched", body_sqli)

    def test_not_found_and_health(self) -> None:
        resp_404 = self.client.get("/items/99999/edit")
        self.assertEqual(resp_404.status_code, 404)
        self.assertIn("404", resp_404.get_data(as_text=True))

        resp_health = self.client.get("/health")
        self.assertEqual(resp_health.status_code, 200)
        self.assertEqual(resp_health.get_json(), {"status": "ok"})


if __name__ == "__main__":
    unittest.main()
