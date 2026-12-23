"""Stage 13 - build dashboard/dashboard.html: an offline dashboard with working filters.

It shows the same six pages as the Power BI report. Anyone can open it in a browser.
Only the numbers are inserted here. The layout and the chart code are in dashboard/template.html.
"""
import json

import pandas as pd
from plotly.offline import get_plotlyjs

from src import config
from src.sql_layer import query
from src.utils import get_logger, load_metrics

log = get_logger("html_dashboard")


def compact(table):
    """Store a table as {column: [values]}. This is smaller than one dictionary per row."""
    return {column: [None if pd.isna(value) else value for value in table[column].tolist()] for column in table}


def run():
    """Fill the template with data and save the finished page."""
    data_folder = config.POWERBI_DIR / "data"
    customers = pd.read_csv(data_folder / "dim_customer.csv")
    customers["cohort"] = customers["cohort_month"].str[:7]
    customers = customers[["customer_id", "country", "market", "cohort", "rfm_segment", "is_lapsed", "order_days",
                           "net_revenue", "expected_revenue_12m", "clv_12m_margin", "churn_probability",
                           "revenue_at_risk", "risk_band", "value_band", "intervention",
                           "expected_revenue_saved", "campaign_cost", "net_benefit"]].round(3)
    monthly = query("""
        SELECT customer_id, STRFTIME(order_date, '%Y-%m') AS month, ROUND(SUM(revenue), 2) AS revenue,
               COUNT(*) AS orders
        FROM order_days GROUP BY 1, 2 ORDER BY 1, 2""")
    data = {
        "customers": compact(customers), "monthly": compact(monthly),
        "survival": compact(pd.read_csv(data_folder / "fact_survival.csv")),
        "recommendations": compact(pd.read_csv(data_folder / "fact_recommendation.csv").round(3)),
        "strategies": compact(pd.read_csv(data_folder / "fact_strategy.csv").round(2)),
        "churn_days": config.CHURN_DAYS, "gross_margin": config.GROSS_MARGIN,
        "test_auc": round(load_metrics("churn_model")["test_metrics"]["roc_auc"], 3),
        "snapshot": str(config.SNAPSHOT_DATE.date()),
        "left_truncated": config.LEFT_TRUNCATED_COHORT, "partial_month": config.PARTIAL_MONTH,
    }
    template = (config.PROJECT_ROOT / "dashboard" / "template.html").read_text(encoding="utf-8")
    page = template.replace("/*PLOTLY*/", get_plotlyjs()).replace("/*DATA*/", json.dumps(data, allow_nan=False))
    (config.PROJECT_ROOT / "dashboard" / "dashboard.html").write_text(page, encoding="utf-8")
    log.info("Saved dashboard.html (%.1f MB)", len(page) / 1e6)
