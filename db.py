"""
db.py — SQLite storage for ScrapeIQ.

Every scrape is saved as a dated "run" with a price snapshot per product, so
prices can be compared across runs. Schema: sql/schema.sql
Analysis queries: sql/queries/*.sql (each file is one report).
"""

import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse, urlunparse

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "data" / "scrapeiq.db"
SCHEMA_PATH = BASE_DIR / "sql" / "schema.sql"
QUERIES_DIR = BASE_DIR / "sql" / "queries"

QUERY_NAMES = sorted(p.stem for p in QUERIES_DIR.glob("*.sql"))


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA_PATH.read_text())
    return con


# ── CLEANING ──

def parse_number(text: Optional[str]) -> Optional[float]:
    """'₹1,299/mo' -> 1299.0, '£51.77' -> 51.77, '4.5 out of 5' -> 4.5, '' -> None."""
    match = re.search(r"\d[\d,]*(?:\.\d+)?", text or "")
    if not match:
        return None
    return float(match.group().replace(",", ""))


def product_key(row: dict) -> Optional[str]:
    """Stable identity for a product: SKU, else product URL (without query string), else name."""
    sku = (row.get("SKU / ID") or "").strip()
    if sku:
        return f"sku:{sku.lower()}"
    url = (row.get("Product URL") or "").strip()
    if url:
        parts = urlparse(url)
        return "url:" + urlunparse((parts.scheme, parts.netloc.lower(), parts.path.rstrip("/"), "", "", ""))
    name = re.sub(r"\s+", " ", (row.get("Product Name") or "").strip().lower())
    return f"name:{name}" if name else None


# ── WRITE ──

def save_run(source_url: str, category: str, rows: list[dict], pages_scraped: int, row_mode: str) -> int:
    """Store one scrape. Returns the new run_id."""
    domain = urlparse(source_url).netloc.lower().removeprefix("www.")

    with closing(connect()) as con, con:
        con.execute("INSERT OR IGNORE INTO competitors (domain) VALUES (?)", (domain,))
        competitor_id = con.execute(
            "SELECT competitor_id FROM competitors WHERE domain = ?", (domain,)
        ).fetchone()[0]

        run_id = con.execute(
            """INSERT INTO scrape_runs (competitor_id, source_url, category, pages_scraped, rows_found, row_mode)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (competitor_id, source_url, category, pages_scraped, len(rows), row_mode),
        ).lastrowid

        skipped = 0
        for row in rows:
            key = product_key(row)
            if not key:
                skipped += 1        # no way to tell which product this is
                continue

            con.execute(
                """INSERT OR IGNORE INTO products (competitor_id, product_key, product_name, category)
                   VALUES (?, ?, ?, ?)""",
                (competitor_id, key, row.get("Product Name") or None, category),
            )
            product_id = con.execute(
                "SELECT product_id FROM products WHERE competitor_id = ? AND product_key = ?",
                (competitor_id, key),
            ).fetchone()[0]

            con.execute(
                """INSERT OR IGNORE INTO price_snapshots
                       (run_id, product_id, price, price_raw, rating, availability, discount_text)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    run_id,
                    product_id,
                    parse_number(row.get("Price")),
                    row.get("Price") or None,
                    parse_number(row.get("Rating")),
                    row.get("Availability") or None,
                    row.get("Discount / Offer") or None,
                ),
            )

        con.execute("UPDATE scrape_runs SET rows_skipped = ? WHERE run_id = ?", (skipped, run_id))

    return run_id


# ── READ ──

def run_query(name: str, params: Optional[dict] = None) -> list[dict]:
    """Run one of the reports in sql/queries/ and return its rows as dicts."""
    if name not in QUERY_NAMES:
        raise ValueError(f"Unknown query '{name}'. Available: {', '.join(QUERY_NAMES)}")
    sql = (QUERIES_DIR / f"{name}.sql").read_text()
    with closing(connect()) as con:
        return [dict(r) for r in con.execute(sql, params or {})]
