"""Stage 6 - monthly cohort retention: heatmap, average curve, comparisons and drop-off points."""
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from statsmodels.stats.proportion import proportions_ztest

from src import config, plot_style as style
from src.sql_layer import query
from src.utils import get_logger, save_metrics, save_table

log = get_logger("cohorts")


def calculate_cohorts_in_pandas(order_days):
    """Repeat the SQL cohort calculation in pandas. Tests check that both agree."""
    table = order_days[["customer_id", "order_date"]].copy()
    table["order_month"] = table["order_date"].dt.to_period("M")
    table["cohort_month"] = table.groupby("customer_id")["order_month"].transform("min")
    month_gap = table["order_month"].astype("int64") - table["cohort_month"].astype("int64")
    active = (table.assign(month_number=month_gap)
              .groupby(["cohort_month", "month_number"])["customer_id"].nunique()
              .unstack(fill_value=0))
    return active.div(active[0], axis=0)


def keep_comparable_cells(cohorts):
    """Remove the left-truncated Dec 2009 cohort and the partial month Dec 2011."""
    cohort_label = pd.to_datetime(cohorts["cohort_month"]).dt.strftime("%Y-%m")
    return cohorts[(cohort_label != config.LEFT_TRUNCATED_COHORT) & (cohorts["is_partial_month"] == 0)]


def average_retention_curve(comparable):
    """Size-weighted retention per month number: total active / total customers observed."""
    curve = comparable.groupby("month_number").agg(active=("active_customers", "sum"),
                                                   observed=("cohort_size", "sum"),
                                                   cohorts=("cohort_month", "nunique")).reset_index()
    curve["retention_rate"] = curve["active"] / curve["observed"]
    curve["change_in_points"] = curve["retention_rate"].diff() * 100
    return curve


def compare_half_years(comparable):
    """Compare months 1-3 retention of Jan-Jun 2010 cohorts with Jan-Jun 2011 cohorts.

    Same calendar months are compared, so the season is similar. We count customer-months.
    A customer can appear up to 3 times, so the p-value is slightly too optimistic.
    """
    early = comparable[comparable["month_number"].between(1, 3)].copy()
    dates = pd.to_datetime(early["cohort_month"])
    early = early[dates.dt.month <= 6].assign(year=dates.dt.year)
    totals = early.groupby("year")[["active_customers", "cohort_size"]].sum()
    _, p_value = proportions_ztest(totals["active_customers"], totals["cohort_size"])
    rates = totals["active_customers"] / totals["cohort_size"]
    return {"retention_m1_m3_2010_h1": rates[2010], "retention_m1_m3_2011_h1": rates[2011],
            "p_value": p_value}


def plot_heatmap(cohorts):
    """Draw the cohort x month heatmap. Month 0 is always 100%, so it is left out."""
    visible = cohorts[cohorts["is_partial_month"] == 0]
    grid = visible.pivot(index="cohort_month", columns="month_number", values="retention_rate")
    sizes = visible.drop_duplicates("cohort_month").set_index("cohort_month")["cohort_size"]
    grid = grid.drop(columns=0).dropna(how="all")
    figure, axis = plt.subplots(figsize=(13, 7.5))
    image = axis.imshow(grid * 100, cmap=style.BLUE_SCALE, aspect="auto", vmin=0, vmax=50)
    for row, column in np.argwhere(grid.notna().to_numpy()):
        value = grid.iat[row, column] * 100
        axis.text(column, row, f"{value:.0f}", ha="center", va="center", fontsize=7.5,
                  color="white" if value > 25 else style.TEXT)
    axis.set_xticks(range(grid.shape[1]), grid.columns)
    axis.set_yticks(range(grid.shape[0]),
                    [f"{pd.Timestamp(month):%b %Y}  (n={sizes[month]})" for month in grid.index])
    axis.set(title="Cohort retention: % of each acquisition cohort buying again in month k",
             xlabel="Months since first purchase")
    axis.grid(False)
    figure.colorbar(image, ax=axis, shrink=0.6, label="Retention (%)")
    figure.text(0.01, -0.01, "Dec 2009 row = existing customers (history starts here), not a true new cohort. "
                "Dec 2011 is excluded because it has 9 days.", color=style.MUTED, fontsize=8.5)
    style.save_figure(figure, "04_cohort_heatmap")


def plot_average_curve(curve):
    """Line chart of average retention for month numbers with at least 6 cohorts."""
    shown = curve[(curve["month_number"] >= 1) & (curve["cohorts"] >= 6)]
    figure, axis = plt.subplots(figsize=(8, 4))
    axis.plot(shown["month_number"], shown["retention_rate"] * 100, color=style.BLUE, marker="o")
    axis.set(title="After the month-1 drop, retention stays in a narrow band", ylim=(0, 35),
             xlabel="Months since first purchase", ylabel="Customers active that month (%)")
    first = shown.iloc[0]
    axis.annotate(f"{first['retention_rate']:.1%} return in month 1", (1, first["retention_rate"] * 100),
                  xytext=(1.6, 28), color=style.TEXT)
    style.save_figure(figure, "05_average_retention_curve")


def run():
    """Create all cohort outputs."""
    cohorts = query("SELECT * FROM cohort_retention")
    comparable = keep_comparable_cells(cohorts)
    curve = average_retention_curve(comparable)
    save_table(cohorts, "cohort_retention_long")
    save_table(curve, "cohort_average_curve")
    plot_heatmap(cohorts)
    plot_average_curve(curve)
    month_one = comparable[comparable["month_number"] == 1]
    large = month_one[month_one["cohort_size"] >= 50].sort_values("retention_rate")
    rates = curve.set_index("month_number")["retention_rate"]
    save_metrics({
        "comparable_cohorts": int(comparable["cohort_month"].nunique()),
        "month_1_retention": rates[1], "month_3_retention": rates[3],
        "month_6_retention": rates[6], "month_12_retention": rates[12],
        "biggest_drop_month": int(curve.loc[curve["change_in_points"].idxmin(), "month_number"]),
        "worst_month_1_cohort": str(large.iloc[0]["cohort_month"])[:7],
        "worst_month_1_retention": large.iloc[0]["retention_rate"],
        "best_month_1_cohort": str(large.iloc[-1]["cohort_month"])[:7],
        "best_month_1_retention": large.iloc[-1]["retention_rate"],
        **compare_half_years(comparable),
    }, "cohorts")
    log.info("Month-1 retention %.1f%%, month-12 retention %.1f%%", 100 * rates[1], 100 * rates[12])
