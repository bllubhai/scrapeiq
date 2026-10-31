-- ScrapeIQ schema (SQLite)
--
--   competitors 1 ──< scrape_runs 1 ──< price_snapshots >── 1 products >── 1 competitors
--
-- A "run" is one scrape of one listing URL. Every run stores a snapshot of each
-- product's price, so prices can be compared across runs over time.

CREATE TABLE IF NOT EXISTS competitors (
    competitor_id INTEGER PRIMARY KEY,
    domain        TEXT NOT NULL UNIQUE              -- e.g. books.toscrape.com
);

CREATE TABLE IF NOT EXISTS scrape_runs (
    run_id        INTEGER PRIMARY KEY,
    competitor_id INTEGER NOT NULL REFERENCES competitors(competitor_id),
    source_url    TEXT    NOT NULL,
    category      TEXT    NOT NULL DEFAULT '',      -- entered by the user: 'sofa', 'books', ...
    scraped_at    TEXT    NOT NULL DEFAULT (datetime('now')),
    pages_scraped INTEGER NOT NULL,
    rows_found    INTEGER NOT NULL,
    rows_skipped  INTEGER NOT NULL DEFAULT 0,       -- rows with no product identity
    row_mode      TEXT    NOT NULL                  -- 'card' (reliable) or 'positional' (may be misaligned)
);

CREATE TABLE IF NOT EXISTS products (
    product_id    INTEGER PRIMARY KEY,
    competitor_id INTEGER NOT NULL REFERENCES competitors(competitor_id),
    product_key   TEXT    NOT NULL,                 -- SKU, else product URL, else normalised name
    product_name  TEXT,
    category      TEXT    NOT NULL DEFAULT '',
    first_seen    TEXT    NOT NULL DEFAULT (datetime('now')),
    UNIQUE (competitor_id, product_key)
);

CREATE TABLE IF NOT EXISTS price_snapshots (
    snapshot_id   INTEGER PRIMARY KEY,
    run_id        INTEGER NOT NULL REFERENCES scrape_runs(run_id),
    product_id    INTEGER NOT NULL REFERENCES products(product_id),
    price         REAL,                             -- cleaned number: '₹1,299/mo' -> 1299.0
    price_raw     TEXT,                             -- the text as scraped, kept for auditing
    rating        REAL,
    availability  TEXT,
    discount_text TEXT,
    UNIQUE (run_id, product_id)                     -- a product is counted once per run
);

CREATE INDEX IF NOT EXISTS idx_runs_competitor  ON scrape_runs(competitor_id, category, run_id);
CREATE INDEX IF NOT EXISTS idx_snapshot_product ON price_snapshots(product_id, run_id);
