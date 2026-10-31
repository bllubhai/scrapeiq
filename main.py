"""
main.py — Competitor Intelligence Scraper Backend (SECURED)
FastAPI server with SSRF protection, rate limiting, input validation.

Run: uvicorn main:app --reload --port 8000
"""

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, field_validator
import requests
from bs4 import BeautifulSoup
import csv
import io
import re
import time
import ipaddress
from urllib.parse import urljoin, urlparse
from typing import Optional
from collections import defaultdict

import db

app = FastAPI(title="ScrapeIQ — Secured")

# ── CORS — localhost only ──
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8000", "http://127.0.0.1:8000", "null"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

app.mount("/static", StaticFiles(directory="static"), name="static")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# ── RATE LIMITER — 10 requests per minute per IP ──
RATE_LIMIT = 10
RATE_WINDOW = 60
request_log: dict = defaultdict(list)


def check_rate_limit(ip: str) -> bool:
    now = time.time()
    window_start = now - RATE_WINDOW
    request_log[ip] = [t for t in request_log[ip] if t > window_start]
    if len(request_log[ip]) >= RATE_LIMIT:
        return False
    request_log[ip].append(now)
    return True


# ── SSRF PROTECTION ──
BLOCKED_HOSTS = {
    "localhost", "127.0.0.1", "0.0.0.0",
    "169.254.169.254", "metadata.google.internal", "::1",
}

PRIVATE_RANGES = [
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
]


def is_safe_url(url: str) -> tuple[bool, str]:
    try:
        parsed = urlparse(url)
    except Exception:
        return False, "Invalid URL format"

    if parsed.scheme not in ("http", "https"):
        return False, f"Only http/https URLs allowed."

    hostname = parsed.hostname or ""
    if not hostname:
        return False, "No hostname in URL."

    if hostname.lower() in BLOCKED_HOSTS:
        return False, "Requests to internal addresses are not allowed."

    try:
        ip = ipaddress.ip_address(hostname)
        for private_range in PRIVATE_RANGES:
            if ip in private_range:
                return False, "Requests to private IP ranges are not allowed."
    except ValueError:
        pass  # It's a domain name, not an IP — fine

    port = parsed.port
    if port and port not in (80, 443, 8080, 8443, 3000, 5000):
        return False, f"Port {port} not allowed."

    parts = hostname.split(".")
    if len(parts) < 2:
        return False, "URL must have a valid domain."

    return True, ""


# ── MODELS WITH VALIDATION ──

ALLOWED_FIELDS = {
    "Product Name", "Price", "Image URL", "Description",
    "Rating", "SKU / ID", "Brand / Category", "Availability",
    "Discount / Offer", "Product URL", "Page Title", "Meta Description"
}

# Fields that describe the whole page, not one product
PAGE_LEVEL_FIELDS = {"Page Title", "Meta Description"}


class PreviewRequest(BaseModel):
    url: str
    pages: int = 1

    @field_validator("url")
    @classmethod
    def validate_url(cls, v):
        v = v.strip()
        if not v or len(v) > 2000:
            raise ValueError("Invalid URL length")
        safe, reason = is_safe_url(v)
        if not safe:
            raise ValueError(reason)
        return v


class ScrapeRequest(BaseModel):
    url: str
    pages: int = 1
    selected_fields: list[str] = []
    category: str = ""
    save: bool = True

    @field_validator("category")
    @classmethod
    def validate_category(cls, v):
        v = re.sub(r"\s+", " ", v.strip().lower())
        if len(v) > 40:
            raise ValueError("Category must be 40 characters or less")
        return v

    @field_validator("url")
    @classmethod
    def validate_url(cls, v):
        v = v.strip()
        if not v or len(v) > 2000:
            raise ValueError("Invalid URL length")
        safe, reason = is_safe_url(v)
        if not safe:
            raise ValueError(reason)
        return v

    @field_validator("pages")
    @classmethod
    def validate_pages(cls, v):
        return max(1, min(int(v), 50))

    @field_validator("selected_fields")
    @classmethod
    def validate_fields(cls, v):
        if len(v) > 20:
            raise ValueError("Max 20 fields")
        return [f for f in v if f in ALLOWED_FIELDS]


# ── FETCH ──

def fetch_page(url: str) -> Optional[BeautifulSoup]:
    try:
        res = requests.get(url, headers=HEADERS, timeout=15, allow_redirects=True)
        res.raise_for_status()
        content = res.content[:5 * 1024 * 1024]  # 5MB cap
        return BeautifulSoup(content, "html.parser")
    except Exception as e:
        print(f"[FETCH ERROR] {url}: {e}")
        return None


def find_next_page_url(soup: BeautifulSoup, current_url: str, page_num: int) -> Optional[str]:
    next_link = soup.find("link", rel="next") or soup.find("a", rel="next")
    if next_link and next_link.get("href"):
        candidate = urljoin(current_url, next_link["href"])
        safe, _ = is_safe_url(candidate)
        if safe:
            return candidate

    for text in ["next", "›", "»", "→", "next page"]:
        btn = soup.find("a", string=re.compile(text, re.IGNORECASE))
        if btn and btn.get("href") and btn["href"] not in ["#", "javascript:void(0)"]:
            candidate = urljoin(current_url, btn["href"])
            safe, _ = is_safe_url(candidate)
            if safe:
                return candidate

    parsed = urlparse(current_url)
    page_match = re.search(r'[?&](page|p|pg|paged)=(\d+)', parsed.query)
    if page_match:
        param_name = page_match.group(1)
        return re.sub(rf'([?&]{param_name}=)\d+', lambda m: m.group(1) + str(page_num), current_url)
    else:
        sep = "&" if "?" in current_url else "?"
        return f"{current_url}{sep}page={page_num}"


# ── FIELD RULES ──
# One rule per field: (CSS selectors, validator, max length).
# Used both to detect which fields a page has and to read them inside each product card.

FIELD_RULES = {
    "Product Name": (
        ["[class*='product-title']", "[class*='product-name']", "[class*='item-title']",
         "[class*='card-title']", "[itemprop='name']", "h2", "h3", "h4"],
        lambda t: 3 < len(t) < 200, 200),
    "Price": (
        ["[class*='price']", "[itemprop='price']", "[class*='mrp']",
         "[class*='offer-price']", "[class*='selling-price']", ".amount"],
        lambda t: bool(re.search(r'[\₹\$\€\£]?\s*[\d,]+\.?\d*', t)) and len(t) < 30, 30),
    "Rating": (
        ["[class*='rating']", "[class*='stars']", "[itemprop='ratingValue']"],
        lambda t: bool(re.search(r'\d', t)) and len(t) < 20, 20),
    "Description": (
        ["[class*='description']", "[itemprop='description']", "[class*='summary']"],
        lambda t: 20 < len(t) < 500, 500),
    "SKU / ID": (
        ["[class*='sku']", "[itemprop='sku']", "[class*='product-id']"],
        lambda t: 2 < len(t) < 50, 50),
    "Brand / Category": (
        ["[class*='brand']", "[itemprop='brand']", "[class*='category']", "[class*='vendor']"],
        lambda t: 1 < len(t) < 60, 60),
    "Availability": (
        ["[class*='stock']", "[class*='availability']", "[itemprop='availability']"],
        lambda t: len(t) < 40, 40),
    "Discount / Offer": (
        ["[class*='discount']", "[class*='offer']", "[class*='badge']", "[class*='sale']"],
        lambda t: bool(re.search(r'\d+%|\boff\b|\bsale\b', t, re.IGNORECASE)) and len(t) < 40, 40),
}

IMAGE_SELECTORS = ["[class*='product'] img", "[class*='item'] img", "[class*='card'] img", "[itemprop='image']"]

# Star ratings are often shown only as a class name, e.g. <p class="star-rating Four">
RATING_WORDS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5"}


def element_text(el, key: str) -> str:
    """Visible text of an element, with fallbacks for names and star ratings."""
    text = el.get_text(strip=True)
    if key == "Product Name":
        # Listing pages often truncate names ("A Light in the ...") but keep the full one in title=
        link = el if el.name == "a" else el.find("a")
        full = el.get("title") or (link.get("title") if link else None)
        if full:
            text = full.strip()
    if key == "Rating" and not re.search(r'\d', text):
        for cls in el.get("class", []):
            if cls.lower() in RATING_WORDS:
                return RATING_WORDS[cls.lower()]
        label = el.get("aria-label") or el.get("data-rating") or el.get("title") or ""
        if re.search(r'\d', label):
            return label.strip()
    return text


def field_matches(root, key: str) -> list[tuple]:
    """(element, text) pairs for one field, in selector priority order.

    An element that wraps another match is skipped, so a price box like
    <div class="product_price"><p class="price_color">£47.82</p> In stock</div>
    yields "£47.82", not "£47.82In stock".
    """
    selectors, validator, max_len = FIELD_RULES[key]
    matches, seen = [], set()
    for sel in selectors:
        for el in root.select(sel):
            if id(el) in seen:
                continue
            seen.add(id(el))
            text = element_text(el, key)
            if text and validator(text) and len(text) <= max_len:
                matches.append((el, text))
    inner = [(el, t) for el, t in matches
             if not any(other is not el and el in other.parents for other, _ in matches)]
    return inner


def extract_all_fields(soup: BeautifulSoup, base_url: str) -> dict:
    """Every value found on the page for each field. Used to show which fields exist."""
    fields = {}

    for key in FIELD_RULES:
        candidates = [text for _, text in field_matches(soup, key)]
        if candidates:
            fields[key] = list(dict.fromkeys(candidates))[:50]

    # Images — special handling
    img_candidates = []
    for sel in IMAGE_SELECTORS:
        for img in soup.select(sel):
            src = image_src(img, base_url)
            if src:
                img_candidates.append(src)
    if img_candidates:
        fields["Image URL"] = list(dict.fromkeys(img_candidates))[:50]

    title = soup.find("title")
    if title:
        fields["Page Title"] = [title.get_text(strip=True)[:200]]

    meta = soup.find("meta", attrs={"name": "description"})
    if meta and meta.get("content"):
        fields["Meta Description"] = [meta["content"][:300]]

    return fields


def image_src(img, base_url: str) -> Optional[str]:
    src = img.get("src") or img.get("data-src") or img.get("data-lazy-src")
    if not src or src.endswith(".svg") or "placeholder" in src.lower():
        return None
    full = urljoin(base_url, src)
    safe, _ = is_safe_url(full)
    return full if safe else None


# ── PRODUCT CARDS ──
# Each product on a listing page sits inside its own repeated container ("card").
# Reading every field from inside the same card keeps a product's name, price and
# rating on the same row. Collecting each field page-wide and pairing them by
# position breaks as soon as one product is missing a field.

def _signature(el) -> tuple:
    return (el.name, tuple(sorted(el.get("class", []))))


def _has_price(el) -> bool:
    selectors, validator, _ = FIELD_RULES["Price"]
    return any(validator(p.get_text(strip=True)) for p in el.select(", ".join(selectors)))


def find_product_cards(soup: BeautifulSoup) -> list:
    """Find the repeated container that holds one product each.

    Walks up from every price element until it reaches an element that has at
    least one sibling with the same tag + classes that also contains a price.
    That repeated element is the product card. Every sibling with the same
    tag + classes is then a card too, including products with no price shown.
    """
    selectors, validator, _ = FIELD_RULES["Price"]
    groups = {}   # (id(parent), signature) -> (parent, signature)
    for price_el in soup.select(", ".join(selectors)):
        if not validator(price_el.get_text(strip=True)):
            continue
        node = price_el
        while node.parent is not None and node.parent.name not in ("body", "html", "[document]"):
            sig = _signature(node)
            twins = [c for c in node.parent.find_all(node.name, recursive=False)
                     if _signature(c) == sig and _has_price(c)]
            if len(twins) >= 2:
                groups.setdefault((id(node.parent), sig), (node.parent, sig))
                break
            node = node.parent

    cards = []
    for parent, sig in groups.values():
        cards.extend(c for c in parent.find_all(sig[0], recursive=False) if _signature(c) == sig)
    return cards if len(cards) >= 2 else []


def extract_card(card, base_url: str) -> dict:
    """One value per field, read only from inside this product card."""
    record = {}
    for key in FIELD_RULES:
        matches = field_matches(card, key)
        if matches:
            record[key] = matches[0][1]

    img = card.find("img")
    if img:
        src = image_src(img, base_url)
        if src:
            record["Image URL"] = src

    link = card.find("a", href=True)
    if link and not link["href"].startswith(("#", "javascript:")):
        href = urljoin(base_url, link["href"])
        if is_safe_url(href)[0]:
            record["Product URL"] = href

    return record


def scrape_pages(url: str, num_pages: int) -> list[dict]:
    all_data = []
    current_url = url
    for page_num in range(1, num_pages + 1):
        print(f"[SCRAPE] Page {page_num}: {current_url}")
        soup = fetch_page(current_url)
        if not soup:
            break
        fields = extract_all_fields(soup, current_url)
        cards = [extract_card(c, current_url) for c in find_product_cards(soup)]
        all_data.append({"page": page_num, "url": current_url, "fields": fields, "cards": cards})
        if page_num < num_pages:
            next_url = find_next_page_url(soup, current_url, page_num + 1)
            if not next_url or next_url == current_url:
                break
            current_url = next_url
            time.sleep(1.2)
    return all_data


def row_mode(all_page_data: list) -> str:
    """'card' when every page was read card-by-card, else 'positional' (rows may be misaligned)."""
    return "card" if all(pd["cards"] for pd in all_page_data) else "positional"


def build_rows(all_page_data: list, selected_fields: list) -> list[dict]:
    rows = []
    for pd in all_page_data:
        fields = pd["fields"]
        page_values = {f: fields.get(f, [""])[0] for f in selected_fields if f in PAGE_LEVEL_FIELDS}

        if pd["cards"]:
            for card in pd["cards"]:
                row = {"Page": pd["page"], "Source URL": pd["url"]}
                for field in selected_fields:
                    row[field] = page_values.get(field, card.get(field, ""))
                if any(card.get(f) for f in selected_fields if f not in PAGE_LEVEL_FIELDS):
                    rows.append(row)
            continue

        # No repeated product cards found (e.g. a single product page):
        # fall back to pairing page-wide values by position.
        max_len = max((len(fields.get(f, [])) for f in selected_fields if f in fields), default=0)
        for i in range(max_len):
            row = {"Page": pd["page"], "Source URL": pd["url"]}
            for field in selected_fields:
                vals = fields.get(field, [])
                row[field] = vals[i] if i < len(vals) else ""
            rows.append(row)
    return rows


# ── ROUTES ──

@app.get("/")
def serve_ui():
    return FileResponse("static/index.html")


@app.post("/preview")
async def preview_fields(req: PreviewRequest, request: Request):
    if not check_rate_limit(request.client.host):
        raise HTTPException(429, "Too many requests. Wait a minute.")
    soup = fetch_page(req.url)
    if not soup:
        raise HTTPException(422, "Could not fetch URL. Check if the site is accessible.")
    fields = extract_all_fields(soup, req.url)
    cards = [extract_card(c, req.url) for c in find_product_cards(soup)]
    product_urls = [c["Product URL"] for c in cards if c.get("Product URL")]
    if product_urls:
        fields["Product URL"] = product_urls
    return {
        "status": "ok",
        "url": req.url,
        "fields_found": list(fields.keys()),
        "preview": {k: v[:3] for k, v in fields.items()},
        "total_fields": len(fields),
        "products_detected": len(cards)
    }


@app.post("/scrape")
async def scrape(req: ScrapeRequest, request: Request):
    if not check_rate_limit(request.client.host):
        raise HTTPException(429, "Too many requests. Wait a minute.")
    if not req.selected_fields:
        raise HTTPException(400, "Select at least one field.")
    all_page_data = scrape_pages(req.url, req.pages)
    if not all_page_data:
        raise HTTPException(422, "No data scraped. Check the URL.")
    rows = build_rows(all_page_data, req.selected_fields)
    mode = row_mode(all_page_data)

    # Save every product field (not just the selected ones) so the price history stays complete
    run_id = None
    if req.save:
        product_fields = sorted(ALLOWED_FIELDS - PAGE_LEVEL_FIELDS)
        run_id = db.save_run(req.url, req.category, build_rows(all_page_data, product_fields),
                             len(all_page_data), mode)
    return {
        "status": "ok",
        "total_rows": len(rows),
        "pages_scraped": len(all_page_data),
        "fields": req.selected_fields,
        "row_mode": mode,
        "run_id": run_id,
        "rows": rows[:200]
    }


@app.get("/insights/{name}")
def insights(name: str):
    if name not in db.QUERY_NAMES:
        raise HTTPException(404, f"Unknown report. Choose one of: {', '.join(db.QUERY_NAMES)}")
    rows = db.run_query(name)
    return {"status": "ok", "report": name, "total_rows": len(rows), "rows": rows}


@app.post("/download")
async def download_csv(req: ScrapeRequest, request: Request):
    if not check_rate_limit(request.client.host):
        raise HTTPException(429, "Too many requests. Wait a minute.")
    all_page_data = scrape_pages(req.url, req.pages)
    rows = build_rows(all_page_data, req.selected_fields)
    if not rows:
        raise HTTPException(422, "No data extracted.")
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)
    output.seek(0)
    domain = urlparse(req.url).netloc.replace("www.", "").replace(".", "_")
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=scrapeiq_{domain}.csv"}
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
