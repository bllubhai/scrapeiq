# ScrapeIQ — Competitor Intelligence Tool

Enter any competitor URL → detect all extractable fields → select what you want → download clean CSV.

No Semrush. No Octoparse. No ₹15,000/month subscriptions.

---

## What It Does

1. Paste any competitor's product/listing page URL
2. Tool scans the page and detects all available fields:
   - Product Name, Price, Images, Description
   - Rating, SKU, Brand, Availability, Discounts
   - Meta data, and anything else on the page
3. Check/uncheck exactly which fields you want
4. Set how many pages to scrape (1–50)
5. Preview the data in a table
6. Download as clean CSV — one click

---

## Setup

```bash
git clone <your-repo>
cd scraper-tool
bash start.sh
```

Opens at: http://localhost:8000

That's it. No accounts. No API keys. No cloud.

---

## How Pagination Works

The tool tries 4 strategies automatically:
1. Looks for `rel="next"` link tag (standard HTML pagination)
2. Looks for Next button by text (Next, ›, », →)
3. Detects `?page=N` or `?p=N` URL patterns and increments
4. Falls back to appending `?page=N` to the URL

For most e-commerce sites (Flipkart, Amazon, Myntra-style), strategy 3 works automatically.

---

## Intelligent Field Detection

The scraper looks for fields using:
- CSS class patterns (`[class*='price']`, `[class*='product-name']`)
- Semantic HTML attributes (`itemprop`, `data-price`)
- Standard structured data patterns
- Price validation (must look like a real price)
- Text length validation (filters junk)

---

## LinkedIn Post Template

> "Built ScrapeIQ — a competitor intelligence tool that does what Semrush, Octoparse, and ParseHub charge ₹15,000/month for.
>
> Enter any competitor URL:
> → Auto-detects all extractable fields (price, product name, images, ratings, SKU, availability)
> → You select exactly what you want
> → Scrapes across multiple pages automatically
> → Downloads as clean CSV
>
> Stack: Python · FastAPI · BeautifulSoup · Vanilla JS
> Zero API keys. Zero cloud. Runs locally on any machine.
>
> Built this because I was doing competitor price tracking manually at my internship — 3 hours a day. This does it in 30 seconds.
>
> [GitHub link]"

---

## Files

```
scraper-tool/
├── main.py           ← FastAPI backend + scraping engine
├── static/
│   └── index.html    ← Full UI (black/white, production grade)
├── requirements.txt
├── start.sh          ← One-click startup
└── README.md
```
