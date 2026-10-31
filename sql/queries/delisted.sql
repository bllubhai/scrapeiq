-- Delisted products: listed in a competitor's previous run of a category but
-- missing from its latest run (removed, out of stock, or moved).

WITH ranked_runs AS (
    SELECT
        run_id,
        competitor_id,
        category,
        scraped_at,
        ROW_NUMBER() OVER (PARTITION BY competitor_id, category ORDER BY run_id DESC) AS recency
    FROM scrape_runs
),
gone AS (
    SELECT prev.competitor_id, prev.category, s.product_id
    FROM ranked_runs prev
    JOIN price_snapshots s ON s.run_id = prev.run_id
    WHERE prev.recency = 2
    EXCEPT
    SELECT latest.competitor_id, latest.category, s.product_id
    FROM ranked_runs latest
    JOIN price_snapshots s ON s.run_id = latest.run_id
    WHERE latest.recency = 1
)
SELECT
    c.domain,
    g.category,
    p.product_name,
    last_seen.price      AS last_price,
    last_seen.scraped_at AS last_seen_at
FROM gone g
JOIN competitors c ON c.competitor_id = g.competitor_id
JOIN products    p ON p.product_id    = g.product_id
JOIN (
    SELECT s.product_id, s.price, r.scraped_at, r.competitor_id, r.category
    FROM price_snapshots s
    JOIN ranked_runs r ON r.run_id = s.run_id
    WHERE r.recency = 2
) last_seen
  ON last_seen.product_id    = g.product_id
 AND last_seen.competitor_id = g.competitor_id
 AND last_seen.category      = g.category
ORDER BY c.domain, g.category, p.product_name;
