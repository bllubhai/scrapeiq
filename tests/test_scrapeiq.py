"""
Tests for row alignment and the SQL layer.

Run: python3 -m unittest discover tests
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bs4 import BeautifulSoup

import db
import main

BASE = "https://shop.example.com/sofas"

# Three products; the middle one has NO price. Pairing names and prices by
# position would give "Oak Bed" the price of "Steel Rack".
LISTING = """
<html><head><title>Sofas</title></head><body>
<ul class="grid">
  <li class="product-card">
    <a href="/p/leather-sofa"><img src="/img/1.jpg"></a>
    <h3 class="product-name">Leather Sofa</h3>
    <span class="price">₹1,299/mo</span>
    <p class="star-rating Four"></p>
  </li>
  <li class="product-card">
    <a href="/p/oak-bed"><img src="/img/2.jpg"></a>
    <h3 class="product-name">Oak Bed</h3>
    <span class="stock">Out of stock</span>
  </li>
  <li class="product-card">
    <a href="/p/steel-rack"><img src="/img/3.jpg"></a>
    <h3 class="product-name">Steel Rack</h3>
    <span class="price">₹499/mo</span>
  </li>
  <li class="product-card">
    <a href="/p/study-table"><img src="/img/4.jpg"></a>
    <h3 class="product-name">Study Table</h3>
    <span class="price">₹699/mo</span>
  </li>
</ul>
</body></html>
"""


def page_data(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    return [{
        "page": 1,
        "url": BASE,
        "fields": main.extract_all_fields(soup, BASE),
        "cards": [main.extract_card(c, BASE) for c in main.find_product_cards(soup)],
    }]


class RowAlignmentTest(unittest.TestCase):

    def test_each_product_keeps_its_own_price(self):
        rows = main.build_rows(page_data(LISTING), ["Product Name", "Price"])
        prices = {r["Product Name"]: r["Price"] for r in rows}
        self.assertEqual(prices["Leather Sofa"], "₹1,299/mo")
        self.assertEqual(prices["Oak Bed"], "")              # missing, not shifted
        self.assertEqual(prices["Steel Rack"], "₹499/mo")
        self.assertEqual(prices["Study Table"], "₹699/mo")

    def test_cards_include_products_without_a_price(self):
        data = page_data(LISTING)
        names = [c.get("Product Name") for c in data[0]["cards"]]
        self.assertIn("Oak Bed", names)
        self.assertEqual(main.row_mode(data), "card")

    def test_price_comes_from_innermost_element(self):
        html = """<div><article class="pod"><h3>Book One</h3>
            <div class="product_price"><p class="price_color">£47.82</p><p>In stock</p></div></article>
            <article class="pod"><h3>Book Two</h3>
            <div class="product_price"><p class="price_color">£19.63</p><p>In stock</p></div></article></div>"""
        rows = main.build_rows(page_data(html), ["Price"])
        self.assertEqual([r["Price"] for r in rows], ["£47.82", "£19.63"])

    def test_star_rating_class_and_product_url(self):
        card = page_data(LISTING)[0]["cards"][0]
        self.assertEqual(card["Rating"], "4")
        self.assertEqual(card["Product URL"], "https://shop.example.com/p/leather-sofa")


class CleaningTest(unittest.TestCase):

    def test_parse_number(self):
        self.assertEqual(db.parse_number("₹1,299/mo"), 1299.0)
        self.assertEqual(db.parse_number("£51.77"), 51.77)
        self.assertIsNone(db.parse_number("Price on request"))
        self.assertIsNone(db.parse_number(None))

    def test_product_key_prefers_sku_then_url_then_name(self):
        self.assertEqual(db.product_key({"SKU / ID": "AB12", "Product URL": "https://x.com/p"}), "sku:ab12")
        self.assertEqual(db.product_key({"Product URL": "https://X.com/p/1/?ref=ad"}), "url:https://x.com/p/1")
        self.assertEqual(db.product_key({"Product Name": "  Oak   Bed "}), "name:oak bed")
        self.assertIsNone(db.product_key({}))


class SqlReportsTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.original_path = db.DB_PATH
        db.DB_PATH = Path(self.tmp.name) / "test.db"

    def tearDown(self):
        db.DB_PATH = self.original_path
        self.tmp.cleanup()

    def save(self, rows):
        return db.save_run(BASE, "sofas", rows, 1, "card")

    def test_price_change_delisting_and_quality(self):
        self.save([
            {"Product Name": "Leather Sofa", "Product URL": f"{BASE}/a", "Price": "₹1,299"},
            {"Product Name": "Steel Rack",   "Product URL": f"{BASE}/b", "Price": "₹499"},
            {"Product Name": "Oak Bed",      "Product URL": f"{BASE}/c", "Price": "₹899"},
        ])
        self.save([
            {"Product Name": "Leather Sofa", "Product URL": f"{BASE}/a", "Price": "₹999"},   # price cut
            {"Product Name": "Steel Rack",   "Product URL": f"{BASE}/b", "Price": "₹499"},   # unchanged
            {"Product Name": "",             "Product URL": "",          "Price": "₹10"},    # no identity
        ])

        changes = db.run_query("price_changes")
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]["product_name"], "Leather Sofa")
        self.assertEqual(changes[0]["pct_change"], -23.1)

        delisted = db.run_query("delisted")
        self.assertEqual([d["product_name"] for d in delisted], ["Oak Bed"])

        quality = db.run_query("data_quality")
        latest = quality[0]
        self.assertEqual(latest["rows_found"], 3)
        self.assertEqual(latest["rows_skipped"], 1)
        self.assertEqual(latest["products_saved"], 2)

        index = db.run_query("price_index")
        self.assertEqual(index[0]["price_index"], 100.0)   # only one competitor -> market average
        self.assertEqual(index[0]["avg_price"], 749.0)


if __name__ == "__main__":
    unittest.main()
