"""Stage 5 - exploratory analysis: trends, segments, lapse patterns and product behaviour."""
import matplotlib.pyplot as plt
import pandas as pd

from src import config, plot_style as style
from src.sql_layer import query
from src.utils import get_logger, save_metrics, save_table

log = get_logger("eda")


def summarise_segments():
    """Return customers, lapse rate and revenue for each RFM segment."""
    return query("""
        SELECT r.rfm_segment, COUNT(*) AS customers, AVG(r.is_lapsed) AS lapse_rate,
               SUM(r.net_revenue) AS net_revenue, AVG(c.avg_order_value) AS avg_order_value,
               MEDIAN(r.recency_days) AS median_recency_days
        FROM rfm_segments r JOIN customer_summary c USING (customer_id)
        GROUP BY 1 ORDER BY net_revenue DESC""")


def lapse_rate_by_order_count(customers):
    """Lapse rate for customers with 1, 2, 3-5, 6-10 and more than 10 order days."""
    groups = pd.cut(customers["order_days"], [0, 1, 2, 5, 10, 10_000],
                    labels=["1", "2", "3-5", "6-10", "11+"])
    return (customers.groupby(groups, observed=True)
            .agg(customers=("customer_id", "size"), lapse_rate=("is_lapsed", "mean"),
                 net_revenue=("net_revenue", "sum")).reset_index())


def plot_revenue_trend(monthly):
    """Stacked bars: revenue from returning customers and from new customers."""
    figure, axis = plt.subplots(figsize=(10, 4))
    labels = pd.to_datetime(monthly["month"]).dt.strftime("%b %y")
    returning, new = monthly["returning_customer_revenue"] / 1e3, monthly["new_customer_revenue"] / 1e3
    axis.bar(labels, returning, color=style.BLUE, width=0.7, label="Returning customers", edgecolor="white")
    axis.bar(labels, new, bottom=returning, color=style.ORANGE, width=0.7, label="New customers",
             edgecolor="white")
    axis.set(title="Revenue peaks every autumn and comes mostly from returning customers",
             ylabel="Revenue (GBP thousand)")
    axis.tick_params(axis="x", rotation=60)
    axis.grid(axis="x", visible=False)
    axis.legend(ncols=2, loc="upper left")
    axis.set_ylim(0, axis.get_ylim()[1] * 1.12)
    figure.text(0.01, -0.03, "Dec 09: every customer looks 'new' because history starts here. "
                "Dec 11 covers only 9 days.", color=style.MUTED, fontsize=8)
    style.save_figure(figure, "01_revenue_trend")


def plot_lapse_by_orders(by_orders):
    """Bar chart of lapse rate by number of order days."""
    figure, axis = plt.subplots(figsize=(6.5, 4))
    bars = axis.bar(by_orders["order_days"].astype(str), by_orders["lapse_rate"] * 100,
                    color=style.BLUE, width=0.6)
    axis.bar_label(bars, fmt="%.0f%%", padding=2)
    axis.set(title="Lapse rate falls sharply as order count grows", xlabel="Order days per customer",
             ylabel="Lapsed customers (%)", ylim=(0, 100))
    axis.grid(axis="x", visible=False)
    style.save_figure(figure, "02_lapse_by_order_count")


def plot_segments(segments):
    """Two aligned bar charts: revenue and lapse rate by segment."""
    ordered = segments.sort_values("net_revenue")
    figure, (left, right) = plt.subplots(1, 2, figsize=(10, 3.8), sharey=True)
    bars = left.barh(ordered["rfm_segment"], ordered["net_revenue"] / 1e6, color=style.BLUE, height=0.6)
    left.bar_label(bars, fmt="%.1fM", padding=3)
    left.set(title="Net revenue (GBP million)")
    bars = right.barh(ordered["rfm_segment"], ordered["lapse_rate"] * 100, color=style.ORANGE, height=0.6)
    right.bar_label(bars, fmt="%.0f%%", padding=3)
    right.set(title="Lapsed customers (%)", xlim=(0, 115))
    for axis in (left, right):
        axis.grid(axis="y", visible=False)
    style.save_figure(figure, "03_rfm_segments")


def run():
    """Create EDA charts, tables and headline numbers."""
    customers, monthly = query("SELECT * FROM customer_summary"), query("SELECT * FROM monthly_revenue")
    segments, by_orders = summarise_segments(), lapse_rate_by_order_count(customers)
    save_table(segments, "eda_rfm_segments")
    save_table(by_orders, "eda_lapse_by_order_count")
    plot_revenue_trend(monthly)
    plot_lapse_by_orders(by_orders)
    plot_segments(segments)
    top_decile = customers.nlargest(round(len(customers) * 0.1), "net_revenue")
    save_metrics({
        "customers": len(customers),
        "orders": int(monthly["orders"].sum()),
        "sales_lines": int(query("SELECT COUNT(*) AS n FROM sales")["n"][0]),
        "gross_revenue": customers["gross_revenue"].sum(),
        "refunded_value": customers["refunded_value"].sum(),
        "net_revenue": customers["net_revenue"].sum(),
        "lapsed_customers": int(customers["is_lapsed"].sum()),
        "lapse_rate": customers["is_lapsed"].mean(),
        "one_time_customers": int((customers["order_days"] == 1).sum()),
        "lapsed_customers_net_revenue": customers.loc[customers["is_lapsed"] == 1, "net_revenue"].sum(),
        "top_10pct_revenue_share": top_decile["net_revenue"].sum() / customers["net_revenue"].sum(),
    }, "eda")
    log.info("%d customers, %.1f%% lapsed at snapshot", len(customers), 100 * customers["is_lapsed"].mean())
