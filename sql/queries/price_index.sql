-- Category price index: each competitor's average price in a category from its
-- latest run, indexed against the average across all competitors (100 = market average).

WITH latest_run AS (
    SELECT competitor_id, category, MAX(run_id) AS run_id
    FROM scrape_runs
    GROUP BY competitor_id, category
),
competitor_prices AS (
    SELECT
        c.domain,
        l.category,
        l.run_id,
        COUNT(s.price)           AS priced_skus,
        ROUND(AVG(s.price), 2)   AS avg_price,
        MIN(s.price)             AS min_price,
        MAX(s.price)             AS max_price
    FROM latest_run l
    JOIN competitors     c ON c.competitor_id = l.competitor_id
    JOIN price_snapshots s ON s.run_id        = l.run_id
    WHERE s.price IS NOT NULL
    GROUP BY c.domain, l.category, l.run_id
)
SELECT
    domain,
    category,
    priced_skus,
    avg_price,
    min_price,
    max_price,
    ROUND(100.0 * avg_price / AVG(avg_price) OVER (PARTITION BY category), 1) AS price_index,
    RANK() OVER (PARTITION BY category ORDER BY avg_price)                    AS cheapest_rank
FROM competitor_prices
ORDER BY category, cheapest_rank;
