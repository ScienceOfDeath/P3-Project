import os
import tempfile
import unittest

# Point the app at a throwaway database before it is imported.
_tmpdir = tempfile.TemporaryDirectory()
os.environ["ITEMS_DATABASE"] = os.path.join(_tmpdir.name, "test.db")

import storage  # noqa: E402
from app import app  # noqa: E402


class AppTestCase(unittest.TestCase):
  def setUp(self):
    fd, self.db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    app.config.update(TESTING=True, DATABASE=self.db_path)
    conn = storage.connect(self.db_path)
    storage.init_db(conn)
    conn.close()
    self.client = app.test_client()

  def tearDown(self):
    os.remove(self.db_path)

  def html(self, response):
    return response.get_data(as_text=True)


class FrontPageTests(AppTestCase):
  def test_lists_all_sample_items(self):
    resp = self.client.get("/")
    self.assertEqual(resp.status_code, 200)
    body = self.html(resp)
    for name, *_ in storage.SAMPLE_ITEMS:
      self.assertIn(name, body)
    self.assertIn(f"{len(storage.SAMPLE_ITEMS)} items", body)

  def test_empty_store_shows_message(self):
    conn = storage.connect(self.db_path)
    conn.execute("DELETE FROM items")
    conn.commit()
    conn.close()
    self.assertIn("There are no items yet", self.html(self.client.get("/")))

  def test_stylesheet_is_served(self):
    resp = self.client.get("/static/style.css")
    self.assertEqual(resp.status_code, 200)
    resp.close()


class SearchTests(AppTestCase):
  def test_matches_name_description_and_category(self):
    body = self.html(self.client.get("/search?q=coffee"))
    self.assertIn("Coffee Mug", body)        # name
    self.assertIn("French Press", body)      # description
    self.assertNotIn("Yoga Mat", body)
    body = self.html(self.client.get("/search?q=sports"))
    self.assertIn("Running Shoes", body)     # category
    self.assertIn("Yoga Mat", body)

  def test_case_insensitive_including_non_ascii(self):
    self.client.post("/items/new", data={"name": "Æblekage", "category": "Bageri"})
    self.assertIn("Coffee Mug", self.html(self.client.get("/search?q=MUG")))
    self.assertIn("Æblekage", self.html(self.client.get("/search?q=æBLE")))

  def test_all_words_must_match(self):
    body = self.html(self.client.get("/search?q=kitchen+mug"))
    self.assertIn("Coffee Mug", body)
    self.assertNotIn("French Press", body)

  def test_no_results(self):
    body = self.html(self.client.get("/search?q=submarine"))
    self.assertIn("0 items found", body)
    self.assertIn("No items match", body)

  def test_wildcards_are_literal(self):
    self.assertIn("0 items found", self.html(self.client.get("/search?q=%25")))

  def test_blank_query_redirects_home(self):
    resp = self.client.get("/search?q=++")
    self.assertEqual(resp.status_code, 302)
    self.assertTrue(resp.headers["Location"].endswith("/"))

  def test_query_is_escaped_and_kept_in_search_box(self):
    body = self.html(self.client.get("/search?q=<script>alert(1)</script>"))
    self.assertNotIn("<script>alert(1)</script>", body)
    self.assertIn('value="&lt;script&gt;alert(1)&lt;/script&gt;"', body)

  def test_sql_injection_attempt_is_harmless(self):
    resp = self.client.get("/search?q=' OR 1=1 --")
    self.assertEqual(resp.status_code, 200)
    self.assertIn("0 items found", self.html(resp))


class ItemTests(AppTestCase):
  def test_add_item_then_find_it(self):
    resp = self.client.post(
      "/items/new",
      data={"name": "Water Bottle", "description": "750 ml steel", "category": "Sports", "price": "14,50"},
      follow_redirects=True,
    )
    self.assertEqual(resp.status_code, 200)
    body = self.html(resp)
    self.assertIn("Added “Water Bottle”", body)
    self.assertIn("14.50", body)
    self.assertIn("Water Bottle", self.html(self.client.get("/")))
    self.assertIn("Water Bottle", self.html(self.client.get("/search?q=steel")))

  def test_validation_errors(self):
    resp = self.client.post("/items/new", data={"name": "  ", "price": "abc"})
    self.assertEqual(resp.status_code, 400)
    body = self.html(resp)
    self.assertIn("Name is required.", body)
    self.assertIn("Price must be a number.", body)
    for bad in ["-5", "nan", "inf"]:
      resp = self.client.post("/items/new", data={"name": "X", "price": bad})
      self.assertEqual(resp.status_code, 400, bad)
    resp = self.client.post("/items/new", data={"name": "x" * 101})
    self.assertIn("at most 100 characters", self.html(resp))

  def test_form_page_loads(self):
    self.assertEqual(self.client.get("/items/new").status_code, 200)

  def test_item_detail_and_404(self):
    self.assertIn("Wireless Mouse", self.html(self.client.get("/items/1")))
    resp = self.client.get("/items/9999")
    self.assertEqual(resp.status_code, 404)
    self.assertIn("Page not found", self.html(resp))
    self.assertEqual(self.client.get("/no-such-page").status_code, 404)


if __name__ == "__main__":
  unittest.main()
