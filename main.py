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
    "Discount / Offer", "Page Title", "Meta Description"
}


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


def extract_all_fields(soup: BeautifulSoup, base_url: str) -> dict:
    fields = {}

    def collect(selectors, key, validator=None, max_len=200):
        candidates = []
        for sel in selectors:
            for el in soup.select(sel):
                text = el.get_text(strip=True)
                if text and (validator is None or validator(text)) and len(text) <= max_len:
                    candidates.append(text)
        if candidates:
            fields[key] = list(dict.fromkeys(candidates))[:50]

    collect(
        ["[class*='product-title']", "[class*='product-name']", "[class*='item-title']",
         "[class*='card-title']", "[itemprop='name']", "h2", "h3"],
        "Product Name",
        lambda t: 3 < len(t) < 200
    )

    collect(
        ["[class*='price']", "[itemprop='price']", "[class*='mrp']",
         "[class*='offer-price']", "[class*='selling-price']", ".amount"],
        "Price",
        lambda t: bool(re.search(r'[\₹\$\€\£]?\s*[\d,]+\.?\d*', t)) and len(t) < 30
    )

    collect(
        ["[class*='rating']", "[class*='stars']", "[itemprop='ratingValue']"],
        "Rating",
        lambda t: bool(re.search(r'\d', t)) and len(t) < 20
    )

    collect(
        ["[class*='description']", "[itemprop='description']", "[class*='summary']"],
        "Description",
        lambda t: 20 < len(t) < 500
    )

    collect(
        ["[class*='sku']", "[itemprop='sku']", "[class*='product-id']"],
        "SKU / ID",
        lambda t: 2 < len(t) < 50
    )

    collect(
        ["[class*='brand']", "[itemprop='brand']", "[class*='category']", "[class*='vendor']"],
        "Brand / Category",
        lambda t: 1 < len(t) < 60
    )

    collect(
        ["[class*='stock']", "[class*='availability']", "[itemprop='availability']"],
        "Availability",
        lambda t: len(t) < 40
    )

    collect(
        ["[class*='discount']", "[class*='offer']", "[class*='badge']", "[class*='sale']"],
        "Discount / Offer",
        lambda t: bool(re.search(r'\d+%|\boff\b|\bsale\b', t, re.IGNORECASE)) and len(t) < 40
    )

    # Images — special handling
    img_candidates = []
    for sel in ["[class*='product'] img", "[class*='item'] img", "[class*='card'] img", "[itemprop='image']"]:
        for img in soup.select(sel):
            src = img.get("src") or img.get("data-src") or img.get("data-lazy-src")
            if src and not src.endswith(".svg") and "placeholder" not in src.lower():
                full = urljoin(base_url, src)
                safe, _ = is_safe_url(full)
                if safe:
                    img_candidates.append(full)
    if img_candidates:
        fields["Image URL"] = list(dict.fromkeys(img_candidates))[:50]

    title = soup.find("title")
    if title:
        fields["Page Title"] = [title.get_text(strip=True)[:200]]

    meta = soup.find("meta", attrs={"name": "description"})
    if meta and meta.get("content"):
        fields["Meta Description"] = [meta["content"][:300]]

    return fields


def scrape_pages(url: str, num_pages: int) -> list[dict]:
    all_data = []
    current_url = url
    for page_num in range(1, num_pages + 1):
        print(f"[SCRAPE] Page {page_num}: {current_url}")
        soup = fetch_page(current_url)
        if not soup:
            break
        fields = extract_all_fields(soup, url)
        all_data.append({"page": page_num, "url": current_url, "fields": fields})
        if page_num < num_pages:
            next_url = find_next_page_url(soup, current_url, page_num + 1)
            if not next_url or next_url == current_url:
                break
            current_url = next_url
            time.sleep(1.2)
    return all_data


def build_rows(all_page_data: list, selected_fields: list) -> list[dict]:
    rows = []
    for pd in all_page_data:
        fields = pd["fields"]
        max_len = max((len(fields.get(f, [])) for f in selected_fields if f in fields), default=0)
        if max_len == 0:
            continue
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
    return {
        "status": "ok",
        "url": req.url,
        "fields_found": list(fields.keys()),
        "preview": {k: v[:3] for k, v in fields.items()},
        "total_fields": len(fields)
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
    return {
        "status": "ok",
        "total_rows": len(rows),
        "pages_scraped": len(all_page_data),
        "fields": req.selected_fields,
        "rows": rows[:200]
    }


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
