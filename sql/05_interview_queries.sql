-- Nine business questions, written the way they are asked in SQL interviews.
-- Each query starts with "-- name:" so that Python can run it and save its result.

-- name: q1_revenue_concentration
-- What share of revenue comes from each 10% of customers? (NTILE + running total)
WITH deciles AS (
    SELECT net_revenue, NTILE(10) OVER (ORDER BY net_revenue DESC, customer_id) AS revenue_decile
    FROM customer_summary
)
SELECT
    revenue_decile,
    COUNT(*)                                                                   AS customers,
    ROUND(SUM(net_revenue), 2)                                                 AS revenue,
    ROUND(100.0 * SUM(net_revenue) / SUM(SUM(net_revenue)) OVER (), 2)         AS revenue_share_pct,
    ROUND(100.0 * SUM(SUM(net_revenue)) OVER (ORDER BY revenue_decile)
          / SUM(SUM(net_revenue)) OVER (), 2)                                  AS cumulative_share_pct
FROM deciles
GROUP BY revenue_decile
ORDER BY revenue_decile;

-- name: q2_month_over_month_growth
-- How fast does revenue grow from month to month? (LAG)
SELECT
    month,
    ROUND(revenue, 2)                                                              AS revenue,
    ROUND(LAG(revenue) OVER (ORDER BY month), 2)                                   AS previous_month,
    ROUND(100.0 * (revenue / LAG(revenue) OVER (ORDER BY month) - 1), 1)           AS growth_pct
FROM monthly_revenue
ORDER BY month;

-- name: q3_second_purchase_speed
-- How many customers buy again, and how quickly? (ROW_NUMBER + self join)
WITH numbered AS (
    SELECT customer_id, order_date,
           ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY order_date) AS order_number
    FROM order_days
)
SELECT
    COUNT(*)                                                                      AS customers,
    COUNT(second_order.customer_id)                                               AS bought_again,
    ROUND(100.0 * COUNT(second_order.customer_id) / COUNT(*), 1)                  AS bought_again_pct,
    MEDIAN(DATE_DIFF('day', first_order.order_date, second_order.order_date))     AS median_days_to_second
FROM numbered first_order
LEFT JOIN numbered second_order
       ON second_order.customer_id = first_order.customer_id AND second_order.order_number = 2
WHERE first_order.order_number = 1;

-- name: q4_reorder_gap_distribution
-- Which inactivity limit is sensible? (LEAD + percentiles)
WITH gaps AS (
    SELECT DATE_DIFF('day', order_date,
                     LEAD(order_date) OVER (PARTITION BY customer_id ORDER BY order_date)) AS gap_days
    FROM order_days
)
SELECT
    COUNT(gap_days)                    AS repeat_gaps,
    QUANTILE_CONT(gap_days, 0.50)      AS p50_days,
    QUANTILE_CONT(gap_days, 0.80)      AS p80_days,
    QUANTILE_CONT(gap_days, 0.90)      AS p90_days,
    ROUND(100.0 * AVG(CASE WHEN gap_days <= $churn_days THEN 1 ELSE 0 END)
          FILTER (WHERE gap_days IS NOT NULL), 1) AS pct_within_churn_window
FROM gaps;

-- name: q5_lapse_rate_by_market
-- Which markets lose most customers? (conditional aggregation + HAVING)
SELECT
    country,
    COUNT(*)                               AS customers,
    ROUND(100.0 * AVG(is_lapsed), 1)       AS lapsed_pct,
    ROUND(SUM(net_revenue), 2)             AS revenue
FROM customer_summary
GROUP BY country
HAVING COUNT(*) >= 20
ORDER BY lapsed_pct DESC, country;

-- name: q6_lapsed_top_customers
-- Which valuable customers have stopped buying? (subquery for a top-10% threshold)
SELECT customer_id, country, order_days, recency_days, ROUND(net_revenue, 2) AS net_revenue
FROM customer_summary
WHERE is_lapsed = 1
  AND net_revenue >= (SELECT QUANTILE_CONT(net_revenue, 0.90) FROM customer_summary)
ORDER BY net_revenue DESC, customer_id
LIMIT 20;

-- name: q7_best_product_per_country
-- What is the best-selling product in each larger market? (rank inside a group + QUALIFY)
SELECT country, stock_code, MAX(description) AS description, ROUND(SUM(line_revenue), 2) AS revenue
FROM sales
WHERE country IN (SELECT country FROM customer_summary GROUP BY country HAVING COUNT(*) >= 20)
GROUP BY country, stock_code
QUALIFY RANK() OVER (PARTITION BY country ORDER BY SUM(line_revenue) DESC) = 1
ORDER BY revenue DESC;

-- name: q8_rolling_revenue
-- What is the smoothed 3-month revenue trend? (window frame)
SELECT
    month,
    ROUND(revenue, 2) AS revenue,
    ROUND(AVG(revenue) OVER (ORDER BY month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW), 2)
        AS rolling_3_month_average
FROM monthly_revenue
ORDER BY month;

-- name: q9_return_after_silence
-- When a customer reaches the churn limit, how often do they come back in the next 180 days?
-- Only silences with 180 more days of data are used, so every customer had the same chance to return.
WITH gaps AS (
    SELECT order_date, LEAD(order_date) OVER (PARTITION BY customer_id ORDER BY order_date) AS next_order
    FROM order_days
)
SELECT
    COUNT(*)                                                                         AS silences,
    ROUND(100.0 * AVG(CASE WHEN DATE_DIFF('day', order_date, next_order) <= $churn_days + 180
                           THEN 1 ELSE 0 END), 1)  AS returned_within_180d_pct
FROM gaps
WHERE DATE_DIFF('day', order_date, $snapshot_date::DATE) >= $churn_days + 180
  AND (next_order IS NULL OR DATE_DIFF('day', order_date, next_order) > $churn_days);
