-- Monthly business trend: revenue from new customers vs returning customers.
CREATE OR REPLACE TABLE monthly_revenue AS
SELECT
    DATE_TRUNC('month', d.order_date)::DATE  AS month,
    COUNT(DISTINCT d.customer_id)            AS active_customers,
    COUNT(*)                                 AS orders,
    SUM(d.revenue)                           AS revenue,
    SUM(CASE WHEN DATE_TRUNC('month', d.order_date) = c.cohort_month
             THEN d.revenue ELSE 0 END)      AS new_customer_revenue,
    SUM(CASE WHEN DATE_TRUNC('month', d.order_date) > c.cohort_month
             THEN d.revenue ELSE 0 END)      AS returning_customer_revenue
FROM order_days d
JOIN customer_summary c USING (customer_id)
GROUP BY 1
ORDER BY 1;
