-- Price changes: every product whose price moved between two consecutive runs.
-- LAG() looks back at the same product's price in its previous snapshot.

WITH history AS (
    SELECT
        c.domain,
        p.category,
        p.product_name,
        r.scraped_at,
        s.price,
        LAG(s.price)        OVER w AS prev_price,
        LAG(r.scraped_at)   OVER w AS prev_scraped_at
    FROM price_snapshots s
    JOIN scrape_runs  r ON r.run_id        = s.run_id
    JOIN products     p ON p.product_id    = s.product_id
    JOIN competitors  c ON c.competitor_id = p.competitor_id
    WHERE s.price IS NOT NULL
    WINDOW w AS (PARTITION BY s.product_id ORDER BY r.run_id)
)
SELECT
    domain,
    category,
    product_name,
    prev_scraped_at,
    scraped_at,
    prev_price,
    price,
    ROUND(price - prev_price, 2)                        AS change,
    ROUND(100.0 * (price - prev_price) / prev_price, 1) AS pct_change
FROM history
WHERE prev_price IS NOT NULL
  AND price <> prev_price
ORDER BY ABS(pct_change) DESC, scraped_at DESC;
