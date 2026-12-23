-- Core analytical tables. The Python code first registers sales and refunds as views.
-- Style used in every file: one CTE (WITH block) per step, so it reads top to bottom.

-- One row per customer and shopping day.
-- Two invoices on the same day are one buying decision, so we count DAYS, not invoices.
CREATE OR REPLACE TABLE order_days AS
SELECT
    customer_id,
    order_date,
    COUNT(DISTINCT invoice_no)  AS invoices,
    COUNT(DISTINCT stock_code)  AS distinct_products,
    SUM(quantity)               AS units,
    SUM(line_revenue)           AS revenue
FROM sales
GROUP BY customer_id, order_date
ORDER BY customer_id, order_date;  -- fixed row order, so every run gives identical results

-- One row per customer: the main reusable table ("customer 360").
CREATE OR REPLACE TABLE customer_summary AS
WITH order_stats AS (
    SELECT
        customer_id,
        MIN(order_date)  AS first_order_date,
        MAX(order_date)  AS last_order_date,
        COUNT(*)         AS order_days,
        SUM(revenue)     AS gross_revenue,
        AVG(revenue)     AS avg_order_value
    FROM order_days
    GROUP BY customer_id
),
refund_stats AS (
    SELECT customer_id, -SUM(line_revenue) AS refunded_value
    FROM refunds
    GROUP BY customer_id
),
main_country AS (
    -- A few customers appear with 2 countries; keep the one with most revenue.
    SELECT customer_id, country
    FROM sales
    GROUP BY customer_id, country
    QUALIFY ROW_NUMBER() OVER (PARTITION BY customer_id
                               ORDER BY SUM(line_revenue) DESC, country) = 1
)
SELECT
    o.customer_id,
    c.country,
    CASE WHEN c.country = 'United Kingdom' THEN 'UK' ELSE 'International' END AS market,
    o.first_order_date,
    o.last_order_date,
    DATE_TRUNC('month', o.first_order_date)::DATE                AS cohort_month,
    o.order_days,
    o.gross_revenue,
    COALESCE(r.refunded_value, 0)                                AS refunded_value,
    o.gross_revenue - COALESCE(r.refunded_value, 0)              AS net_revenue,
    o.avg_order_value,
    DATE_DIFF('day', o.first_order_date, $snapshot_date::DATE)   AS tenure_days,
    DATE_DIFF('day', o.last_order_date,  $snapshot_date::DATE)   AS recency_days,
    (DATE_DIFF('day', o.last_order_date, $snapshot_date::DATE) > $churn_days)::INT AS is_lapsed
FROM order_stats o
JOIN main_country c USING (customer_id)
LEFT JOIN refund_stats r USING (customer_id)
ORDER BY o.customer_id;
