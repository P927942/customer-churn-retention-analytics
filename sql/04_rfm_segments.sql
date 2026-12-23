-- RFM segmentation: Recency, Frequency, Monetary. NTILE(5) gives scores from 1 to 5.
CREATE OR REPLACE TABLE rfm_segments AS
WITH scores AS (
    SELECT
        customer_id, recency_days, order_days, net_revenue, is_lapsed,
        NTILE(5) OVER (ORDER BY recency_days DESC, customer_id)  AS r_score,  -- 5 = bought recently
        NTILE(5) OVER (ORDER BY order_days, customer_id)         AS f_score,  -- 5 = buys often
        NTILE(5) OVER (ORDER BY net_revenue, customer_id)        AS m_score   -- 5 = spends most
    FROM customer_summary
)
SELECT
    *,
    CASE   -- the first true rule wins, so the order of rules matters
        WHEN r_score >= 4 AND f_score >= 4 AND m_score >= 4 THEN 'Champions'
        WHEN r_score >= 3 AND f_score >= 3                  THEN 'Loyal'
        WHEN r_score >= 4                                   THEN 'New or Promising'
        WHEN r_score <= 2 AND f_score >= 4                  THEN 'At Risk High Value'
        WHEN r_score = 1                                    THEN 'Lost'
        ELSE 'Needs Attention'
    END AS rfm_segment
FROM scores;
