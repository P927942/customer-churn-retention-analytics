"""Stage 11 - write the star schema (dimension and fact tables) that Power BI loads as CSV files."""
import pandas as pd

from src import config
from src.sql_layer import query
from src.utils import get_logger, load_metrics, load_parquet

log = get_logger("powerbi_data")
OUTPUT_DIR = config.POWERBI_DIR / "data"


def build_dim_customer():
    """One row per customer: description, history, forecast, risk and recommended action."""
    customers = query("""
        SELECT c.customer_id, c.country, c.market, c.cohort_month, c.first_order_date, c.last_order_date,
               c.order_days, c.net_revenue, c.recency_days, c.is_lapsed, r.rfm_segment
        FROM customer_summary c JOIN rfm_segments r USING (customer_id)""")
    clv = load_parquet(config.PROCESSED_DIR / "clv.parquet")[
        ["customer_id", "p_alive", "expected_revenue_12m", "clv_12m_margin"]]
    risk = load_parquet(config.PROCESSED_DIR / "customer_risk_value.parquet")[
        ["customer_id", "churn_probability", "revenue_at_risk", "risk_band", "value_band"]]
    plan = pd.read_csv(config.TABLES_DIR / "retention_customer_action_list.csv")[
        ["customer_id", "intervention", "expected_revenue_saved", "margin_saved", "campaign_cost", "net_benefit"]]
    table = customers.merge(clv, on="customer_id").merge(risk, on="customer_id", how="left").merge(
        plan, on="customer_id", how="left")
    # Lapsed customers have no 90-day risk score: they are already inactive (some will still come back).
    table["risk_band"] = table["risk_band"].fillna("Already lapsed")
    table["value_band"] = table["value_band"].fillna("Already lapsed")
    table["intervention"] = table["intervention"].fillna("No action")
    # Number columns that let Power BI sort the bands High, Medium, Low instead of alphabetically.
    band_order = {"High": 1, "Medium": 2, "Low": 3, "Already lapsed": 4}
    table["risk_band_sort"] = table["risk_band"].map(band_order)
    table["value_band_sort"] = table["value_band"].map(band_order)
    table["status"] = table["is_lapsed"].map({1: "Lapsed", 0: "Active"})
    return table


def build_dim_date():
    """One row per calendar day. Power BI needs an unbroken date table for time analysis."""
    dates = pd.DataFrame({"date": pd.date_range(config.DATA_START, "2011-12-31")})
    dates["year"] = dates["date"].dt.year
    dates["quarter"] = "Q" + dates["date"].dt.quarter.astype(str)
    dates["month_name"] = dates["date"].dt.strftime("%b %Y")
    dates["month_sort"] = dates["date"].dt.year * 100 + dates["date"].dt.month
    return dates


def build_expected_values(tables):
    """Correct answers for all 29 measures, calculated in pandas. Compare them with Power BI Desktop."""
    customers, orders, cohorts = tables["dim_customer"], tables["fact_orders"], tables["fact_cohort"]
    active = customers[customers["is_lapsed"] == 0]
    complete = cohorts[cohorts["is_partial_month"] == 0]
    comparable = cohorts[cohorts["is_comparable"] == 1]
    month_one, month_twelve = [comparable[comparable["month_number"] == month] for month in [1, 12]]
    order_month = pd.to_datetime(orders["order_date"]).dt.strftime("%b %Y")
    october, november = [orders.loc[order_month == month, "revenue"].sum() for month in ["Oct 2011", "Nov 2011"]]
    survival, strategy = tables["fact_survival"], tables["fact_strategy"]
    cost, benefit = customers["campaign_cost"].sum(), customers["net_benefit"].sum()

    def retention(rows):
        return rows["active_customers"].sum() / rows["cohort_size"].sum()

    no_filter = {
        "Total Customers": len(customers), "Active Customers": len(active),
        "Lapsed Customers": customers["is_lapsed"].sum(), "Lapse Rate": customers["is_lapsed"].mean(),
        "Net Revenue": customers["net_revenue"].sum(), "Net Revenue Share": 1.0,
        "Expected Revenue 12M": customers["expected_revenue_12m"].sum(),
        "CLV 12M Margin": customers["clv_12m_margin"].sum(), "Average CLV": customers["clv_12m_margin"].mean(),
        "Average 90-Day Lapse Risk": active["churn_probability"].mean(),
        "Revenue at Risk": customers["revenue_at_risk"].sum(),
        "Revenue at Risk %": customers["revenue_at_risk"].sum() / active["expected_revenue_12m"].sum(),
        "Projected Revenue Saved (Simulated)": customers["expected_revenue_saved"].sum(),
        "Planned Campaign Cost (Simulated)": cost, "Projected Net Benefit (Simulated)": benefit,
        "Projected ROI (Simulated)": benefit / cost,
        "Order Revenue": orders["revenue"].sum(), "Orders": len(orders),
        "Average Order Value": orders["revenue"].mean(), "Buying Customers": orders["customer_id"].nunique(),
        "Retention Rate": retention(complete), "Comparable Retention": retention(comparable),
        "Month 1 Retention": retention(month_one), "Month 12 Retention": retention(month_twelve),
        "Recommendation Net Benefit (Simulated)": tables["fact_recommendation"]["net_benefit"].sum()}
    one_item = [
        ("Revenue Previous Month", "dim_date[month_name] = Nov 2011", october),
        ("Revenue Growth %", "dim_date[month_name] = Nov 2011", november / october - 1),
        ("Survival Probability", "fact_survival[day] = 90",
         survival.loc[survival["day"] == 90, "survival_probability"].iloc[0]),
        ("Strategy Net Benefit (Simulated)", "fact_strategy[strategy] = Optimized plan",
         strategy.loc[strategy["strategy"] == "Optimized plan", "net_benefit"].iloc[0])]
    rows = [(name, "none", value) for name, value in no_filter.items()] + one_item
    return pd.DataFrame(rows, columns=["measure", "filter", "expected_value"])


def run():
    """Save all Power BI tables."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    customers = build_dim_customer()
    orders = query("SELECT customer_id, order_date, revenue, units, invoices FROM order_days")
    cohorts = query("""
        SELECT cohort_month, STRFTIME(cohort_month, '%Y-%m') AS cohort_label, month_number, cohort_size,
               active_customers, is_partial_month
        FROM cohort_retention ORDER BY cohort_month, month_number""")
    is_true_cohort = cohorts["cohort_label"] != config.LEFT_TRUNCATED_COHORT
    cohorts["is_comparable"] = (is_true_cohort & (cohorts["is_partial_month"] == 0)).astype(int)
    recommendations = pd.read_csv(config.TABLES_DIR / "retention_recommendations.csv")
    recommendations["segment"] = (recommendations["risk_band"] + " risk / " + recommendations["value_band"] + " value")
    tables = {
        "dim_customer": customers, "dim_date": build_dim_date(), "fact_orders": orders, "fact_cohort": cohorts,
        "fact_survival": pd.read_csv(config.TABLES_DIR / "survival_curve.csv"),
        "fact_recommendation": recommendations,
        "fact_strategy": pd.read_csv(config.TABLES_DIR / "retention_strategy_comparison.csv")[
            ["strategy", "customers", "campaign_cost", "net_benefit", "roi"]],
    }
    for name, table in tables.items():
        table.round(6).to_csv(OUTPUT_DIR / f"{name}.csv", index=False, date_format="%Y-%m-%d")
    build_expected_values(tables).to_csv(
        config.POWERBI_DIR / "expected_measure_values.csv", index=False)
    assert abs(customers["net_benefit"].sum() - load_metrics("retention")["plan"]["net_benefit"]) < 0.01
    log.info("Saved %d Power BI tables", len(tables))
