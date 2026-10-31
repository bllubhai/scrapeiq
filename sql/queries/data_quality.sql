-- Data quality report: one row per run, showing how complete and plausible the data is.
-- A run with many missing or suspicious prices should not be trusted for analysis.

SELECT
    r.run_id,
    c.domain,
    r.category,
    r.scraped_at,
    r.row_mode,
    r.rows_found,
    r.rows_skipped,
    COUNT(s.snapshot_id)                                              AS products_saved,
    SUM(s.price IS NULL)                                              AS missing_price,
    ROUND(100.0 * SUM(s.price IS NULL) / COUNT(s.snapshot_id), 1)     AS pct_missing_price,
    SUM(s.rating IS NULL)                                             AS missing_rating,
    SUM(s.price <= 0 OR s.price > 1000000)                            AS suspicious_price,
    CASE
        WHEN r.row_mode <> 'card'                                         THEN 'CHECK: rows may be misaligned'
        WHEN 1.0 * SUM(s.price IS NULL) / COUNT(s.snapshot_id) > 0.2      THEN 'CHECK: >20% prices missing'
        WHEN SUM(s.price <= 0 OR s.price > 1000000) > 0                   THEN 'CHECK: suspicious prices'
        ELSE 'OK'
    END                                                               AS status
FROM scrape_runs r
JOIN competitors          c ON c.competitor_id = r.competitor_id
LEFT JOIN price_snapshots s ON s.run_id        = r.run_id
GROUP BY r.run_id
ORDER BY r.run_id DESC;
