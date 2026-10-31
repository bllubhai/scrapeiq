# ScrapeIQ — Competitor Price Intelligence

Paste a competitor's product listing URL → ScrapeIQ detects the product fields, scrapes them
across pages, and **saves every scrape to a SQL database** so you can track price changes,
compare competitors and audit data quality over time.

No Semrush. No Octoparse. No ₹15,000/month subscriptions. Runs locally, no API keys.

**Stack:** Python · FastAPI · BeautifulSoup · SQLite (SQL) · Vanilla JS

---

## What It Does

1. Paste a competitor's product/listing page URL and (optionally) a category, e.g. `sofas`
2. ScrapeIQ scans the page and detects the available fields:
   Product Name, Price, Rating, SKU, Brand, Availability, Discount, Product URL, Image…
3. Pick the fields you want and how many pages to scrape (1–50)
4. Preview the table or download a clean CSV
5. Every preview scrape is saved as a dated **run** in `data/scrapeiq.db`
6. Open **Price History** to run the SQL reports below

---

## Setup

```bash
git clone https://github.com/bllubhai/scrapeiq.git
cd scrapeiq
bash start.sh
```

Opens at: http://localhost:8000

---

## How rows stay accurate

A listing page shows many products, each inside a repeated container (a "card").
ScrapeIQ finds those cards by walking up from every price on the page until it reaches
an element that repeats with the same tag and classes. It then reads **every field from
inside the same card**, so a product's name, price and rating always stay on one row.
A product with a missing price gets a blank price instead of its neighbour's.

If a page has no repeated cards (e.g. a single product page), it falls back to pairing
values by position and marks the run as `positional` so the data-quality report flags it.

Other cleaning steps:
- The innermost matching element is used, so `£47.82` is read without the surrounding "In stock" text
- Star ratings shown only as CSS classes (`star-rating Four`) are converted to numbers
- Prices are converted from text to numbers (`₹1,299/mo` → `1299.0`), and the raw text is kept for auditing
- Each product gets a stable key: SKU, else product URL (without tracking parameters), else normalised name

---

## Database

```
competitors 1 ──< scrape_runs 1 ──< price_snapshots >── 1 products >── 1 competitors
```

| Table | One row per | Key columns |
|---|---|---|
| `competitors` | website | `domain` |
| `scrape_runs` | scrape of one URL | `scraped_at`, `category`, `rows_found`, `rows_skipped`, `row_mode` |
| `products` | product of a competitor | `product_key`, `product_name`, `category` |
| `price_snapshots` | product in a run | `price`, `price_raw`, `rating`, `availability`, `discount_text` |

Full schema: [`sql/schema.sql`](sql/schema.sql)

---

## SQL Reports

Each report is one file in [`sql/queries/`](sql/queries). Run them in the app (**Price History**),
from the terminal, or open `data/scrapeiq.db` in any SQLite tool / Power BI.

| Report | Question it answers | SQL used |
|---|---|---|
| [`price_changes`](sql/queries/price_changes.sql) | Which products changed price since the last scrape, and by how much? | `LAG()` window function, CTE, joins |
| [`price_index`](sql/queries/price_index.sql) | How does each competitor's average price compare to the market (100 = average)? | CTEs, `AVG() OVER`, `RANK()` |
| [`delisted`](sql/queries/delisted.sql) | Which products disappeared between the last two scrapes? | `ROW_NUMBER()`, `EXCEPT` |
| [`data_quality`](sql/queries/data_quality.sql) | Can each run be trusted? Missing / suspicious prices, skipped rows | `LEFT JOIN`, conditional aggregation, `CASE` |

```bash
python3 report.py                 # list reports
python3 report.py price_changes   # print one
```

Example (`data_quality`):

```
run_id  domain              category  row_mode  rows_found  products_saved  pct_missing_price  status
2       books.toscrape.com  mystery   card      32          32              0.0                OK
1       books.toscrape.com  mystery   card      32          32              0.0                OK
```

---

## Tests

```bash
python3 -m unittest discover tests
```

Covers row alignment when a product has no price, price/rating cleaning, product keys,
and all four SQL reports on a small two-run dataset.

---

## How Pagination Works

The tool tries 4 strategies automatically:
1. Looks for `rel="next"` link tag (standard HTML pagination)
2. Looks for Next button by text (Next, ›, », →)
3. Detects `?page=N` or `?p=N` URL patterns and increments
4. Falls back to appending `?page=N` to the URL

---

## Security

- SSRF protection: blocks localhost, private IP ranges and cloud metadata addresses
- Rate limit: 10 requests per minute per IP
- Input validation on URLs, page counts, fields and category
- 5 MB response cap and a 1.2 s delay between pages

Scrape only public pages and respect each site's `robots.txt` and terms of use.

---

## Files

```
scrapeiq/
├── main.py             ← FastAPI backend + scraping engine
├── db.py               ← SQLite storage: cleaning, saving runs, running reports
├── report.py           ← print any SQL report in the terminal
├── sql/
│   ├── schema.sql      ← tables and indexes
│   └── queries/        ← one .sql file per report
├── tests/              ← unit tests
├── static/
│   └── index.html      ← UI
├── requirements.txt
├── start.sh            ← one-click startup
└── README.md
```
