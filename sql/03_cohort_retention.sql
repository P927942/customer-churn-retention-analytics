-- Monthly cohort retention: of the customers who first bought in month M,
-- what share bought again exactly k months later?
CREATE OR REPLACE TABLE cohort_retention AS
WITH customer_months AS (          -- one row per customer per active month
    SELECT DISTINCT
        d.customer_id,
        c.cohort_month,
        DATE_DIFF('month', c.cohort_month, DATE_TRUNC('month', d.order_date)::DATE) AS month_number
    FROM order_days d
    JOIN customer_summary c USING (customer_id)
),
cohort_sizes AS (
    SELECT cohort_month, COUNT(*) AS cohort_size
    FROM customer_summary
    GROUP BY cohort_month
),
grid AS (                          -- every cohort x month we could observe, even with 0 buyers
    SELECT
        s.cohort_month,
        s.cohort_size,
        k.month_number
    FROM cohort_sizes s
    CROSS JOIN (SELECT UNNEST(RANGE(0, 25)) AS month_number) k
    WHERE s.cohort_month + TO_MONTHS(k.month_number::INT) <= DATE_TRUNC('month', $snapshot_date::DATE)
)
SELECT
    g.cohort_month,
    g.cohort_size,
    g.month_number::INT                                        AS month_number,
    COUNT(m.customer_id)                                       AS active_customers,
    COUNT(m.customer_id) * 1.0 / g.cohort_size                 AS retention_rate,
    -- December 2011 has only 9 days of data, so it must not be compared with full months
    (g.cohort_month + TO_MONTHS(g.month_number::INT)
        = DATE_TRUNC('month', $snapshot_date::DATE))::INT      AS is_partial_month
FROM grid g
LEFT JOIN customer_months m
       ON m.cohort_month = g.cohort_month
      AND m.month_number = g.month_number
GROUP BY g.cohort_month, g.cohort_size, g.month_number
ORDER BY g.cohort_month, g.month_number;
