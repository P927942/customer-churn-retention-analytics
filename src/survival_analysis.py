"""Stage 7 - survival analysis: how long do customers stay active before their FIRST lapse?

Event    = the first time a customer is silent for more than CHURN_DAYS days.
Duration = days from the first order until that silence passes CHURN_DAYS.
Censored = the customer has not lapsed yet on the last day of the data.
"""
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from lifelines import CoxPHFitter, KaplanMeierFitter
from lifelines.statistics import multivariate_logrank_test, proportional_hazard_test
from lifelines.utils import concordance_index

from src import config, plot_style as style
from src.sql_layer import query
from src.utils import get_logger, save_metrics, save_table

log = get_logger("survival")

COX_FEATURES = ["log_first_order_value", "log_first_order_products", "is_uk", "acquired_in_autumn"]


def build_survival_table(order_days, snapshot_date, churn_days):
    """Return one row per customer with duration_days and event (1 = lapsed, 0 = censored)."""
    table = order_days[["customer_id", "order_date"]].sort_values(["customer_id", "order_date"]).copy()
    next_order = table.groupby("customer_id")["order_date"].shift(-1)
    # The gap after the last order runs until the snapshot date.
    table["gap_days"] = (next_order.fillna(snapshot_date) - table["order_date"]).dt.days
    first_order = table.groupby("customer_id")["order_date"].min()
    first_long_gap = table[table["gap_days"] > churn_days].groupby("customer_id")["order_date"].min()

    survival = first_order.rename("first_order_date").to_frame()
    survival["order_before_lapse"] = first_long_gap  # empty (NaT) when the customer never lapsed
    survival["event"] = survival["order_before_lapse"].notna().astype(int)
    lapse_date = survival["order_before_lapse"] + pd.Timedelta(days=churn_days)
    end_date = lapse_date.fillna(snapshot_date)
    survival["duration_days"] = (end_date - survival["first_order_date"]).dt.days
    return survival.reset_index().drop(columns="order_before_lapse")


def build_second_order_table(order_days, snapshot_date):
    """Time from first to second order. Here event = 1 is GOOD news: the customer came back.

    This table does not use CHURN_DAYS at all, so its results do not depend on that choice.
    """
    ordered = order_days.sort_values(["customer_id", "order_date"])
    first = ordered.groupby("customer_id")["order_date"].nth(0).to_numpy()
    second = ordered.groupby("customer_id")["order_date"].apply(
        lambda dates: dates.iloc[1] if len(dates) > 1 else pd.NaT)
    table = pd.DataFrame({"customer_id": second.index, "first_order_date": first, "second": second.values})
    table["event"] = table["second"].notna().astype(int)
    table["duration_days"] = (table["second"].fillna(snapshot_date) - table["first_order_date"]).dt.days
    return table.drop(columns="second")


def add_first_order_features(survival, order_days, customers):
    """Add facts known on day 1 only. Later facts would leak the future into the model."""
    first_orders = order_days.rename(columns={"order_date": "first_order_date"})[
        ["customer_id", "first_order_date", "revenue", "distinct_products"]]
    table = survival.merge(first_orders, on=["customer_id", "first_order_date"])
    table = table.merge(customers[["customer_id", "market"]], on="customer_id")
    table["log_first_order_value"] = np.log1p(table["revenue"])
    table["log_first_order_products"] = np.log1p(table["distinct_products"])
    table["is_uk"] = (table["market"] == "UK").astype(int)
    table["acquired_in_autumn"] = table["first_order_date"].dt.month.isin([9, 10, 11]).astype(int)
    table["first_order_value_band"] = pd.qcut(table["revenue"], 3, labels=["Low", "Medium", "High"]).astype(str)
    table["season"] = np.where(table["acquired_in_autumn"] == 1, "Sep-Nov", "Other months")
    return table


def compare_segments(table, column):
    """Kaplan-Meier numbers for each group, plus the log-rank test across the groups."""
    test = multivariate_logrank_test(table["duration_days"], table[column], table["event"])
    rows = []
    for group_name, group in table.groupby(column):
        curve = KaplanMeierFitter().fit(group["duration_days"], group["event"])
        rows.append({"segment_type": column, "segment": group_name, "customers": len(group),
                     "lapsed": int(group["event"].sum()),
                     "median_survival_days": curve.median_survival_time_,
                     "survival_180d": float(curve.predict(180)), "survival_365d": float(curve.predict(365)),
                     "logrank_p_value": test.p_value})
    return pd.DataFrame(rows)


def fit_cox_model(table):
    """Fit a Cox model, measure it on unseen (later) customers and test its main assumption."""
    data = table[COX_FEATURES + ["duration_days", "event", "first_order_date"]].sort_values("first_order_date")
    split = int(len(data) * 0.7)  # train on older customers, test on newer ones
    train, test = data.iloc[:split].drop(columns="first_order_date"), data.iloc[split:]
    train_model = CoxPHFitter().fit(train, "duration_days", "event")
    # Higher hazard means shorter survival, so the score needs a minus sign.
    test_score = concordance_index(test["duration_days"],
                                   -train_model.predict_partial_hazard(test[COX_FEATURES]), test["event"])
    full = data.drop(columns="first_order_date")
    model = CoxPHFitter().fit(full, "duration_days", "event")
    assumption = proportional_hazard_test(model, full, time_transform="rank").summary["p"]
    result = model.summary[["exp(coef)", "exp(coef) lower 95%", "exp(coef) upper 95%", "p"]].reset_index()
    result.columns = ["feature", "hazard_ratio", "ci_low", "ci_high", "p_value"]
    result["ph_test_p_value"] = result["feature"].map(assumption)
    result["ph_assumption_ok"] = result["ph_test_p_value"] > 0.05
    return result, {"cox_concordance_train": train_model.concordance_index_, "cox_concordance_test": test_score}


def fit_cox_by_period(table, split_day=180):
    """Let effects differ early and late, because constant hazard ratios may not hold.

    Early model: follow everybody only until split_day. Late model: only people who survived it.
    """
    early = table[COX_FEATURES + ["duration_days", "event"]].copy()
    early.loc[early["duration_days"] > split_day, "event"] = 0
    early["duration_days"] = early["duration_days"].clip(upper=split_day)
    late = table.loc[table["duration_days"] > split_day, COX_FEATURES + ["duration_days", "event"]].copy()
    late["duration_days"] -= split_day
    results = []
    for period, data in [(f"days 0-{split_day}", early), (f"after day {split_day}", late)]:
        summary = CoxPHFitter().fit(data, "duration_days", "event").summary
        results.append(pd.DataFrame({"period": period, "feature": summary.index,
                                     "hazard_ratio": summary["exp(coef)"].values, "p_value": summary["p"].values}))
    return pd.concat(results, ignore_index=True)


def plot_survival(table):
    """Overall curve with confidence band, and curves by first order value."""
    figure, (left, right) = plt.subplots(1, 2, figsize=(12, 4.3), sharey=True)
    overall = KaplanMeierFitter().fit(table["duration_days"], table["event"], label="All customers")
    overall.plot_survival_function(ax=left, color=style.BLUE, legend=False)
    left.axhline(0.5, color=style.GREY, linewidth=1, linestyle="--")
    left.set(title=f"{1 - float(overall.predict(config.CHURN_DAYS)):.0%} lapse straight after the first order",
             ylabel="Share not yet lapsed", xlabel="Days since first order", ylim=(0, 1.02))
    for color, band in zip(style.SERIES_COLORS, ["High", "Medium", "Low"]):
        group = table[table["first_order_value_band"] == band]
        KaplanMeierFitter().fit(group["duration_days"], group["event"], label=f"{band} first order value"
                                ).plot_survival_function(ax=right, color=color, ci_show=False)
    right.set(title="A bigger first order goes with longer survival", xlabel="Days since first order")
    figure.text(0.01, -0.03, f"The curve is flat until day {config.CHURN_DAYS} by definition: a lapse needs "
                f"{config.CHURN_DAYS} silent days.", color=style.MUTED, fontsize=8.5)
    style.save_figure(figure, "06_survival_curves")


def plot_second_order(curve, probabilities):
    """Line chart: share of new customers who have placed a second order by each day."""
    figure, axis = plt.subplots(figsize=(8, 4))
    axis.plot(curve["day"], curve["repeat_probability"] * 100, color=style.BLUE)
    for day in [30, 90, 180, 365]:
        value = probabilities[f"repeat_by_{day}d"] * 100
        axis.plot(day, value, "o", color=style.BLUE, markeredgecolor="white", markersize=8)
        axis.annotate(f"day {day}: {value:.0f}%", (day, value), xytext=(8, -14), textcoords="offset points")
    axis.set(title="How quickly new customers place a second order", xlabel="Days since first order",
             ylabel="Customers who ordered again (%)", ylim=(0, 100))
    style.save_figure(figure, "06b_time_to_second_order")


def run():
    """Create all survival outputs."""
    order_days, customers = query("SELECT * FROM order_days"), query("SELECT * FROM customer_summary")
    everyone = add_first_order_features(
        build_survival_table(order_days, config.SNAPSHOT_DATE, config.CHURN_DAYS), order_days, customers)
    # Dec 2009 customers started before our data, so their real duration is unknown.
    table = everyone[everyone["first_order_date"].dt.strftime("%Y-%m") != config.LEFT_TRUNCATED_COHORT].copy()

    overall = KaplanMeierFitter().fit(table["duration_days"], table["event"])
    curve = overall.survival_function_.reset_index()
    curve.columns = ["day", "survival_probability"]
    segments = pd.concat([compare_segments(table, column) for column in
                          ["market", "first_order_value_band", "season"]], ignore_index=True)
    cox_table, cox_scores = fit_cox_model(table)
    sensitivity = []
    for churn_days in config.CHURN_DAYS_SENSITIVITY:
        variant = build_survival_table(order_days, config.SNAPSHOT_DATE, churn_days)
        variant = variant[variant["customer_id"].isin(table["customer_id"])]
        fitted = KaplanMeierFitter().fit(variant["duration_days"], variant["event"])
        sensitivity.append({"churn_days": churn_days, "lapsed_share": variant["event"].mean(),
                            "median_survival_days": fitted.median_survival_time_,
                            "survival_365d": float(fitted.predict(365))})
    second = build_second_order_table(order_days, config.SNAPSHOT_DATE)
    second = second[second["customer_id"].isin(table["customer_id"])]
    second_fit = KaplanMeierFitter().fit(second["duration_days"], second["event"])
    second_curve = (1 - second_fit.survival_function_).reset_index()
    second_curve.columns = ["day", "repeat_probability"]
    repeat = {f"repeat_by_{day}d": 1 - float(second_fit.predict(day)) for day in [30, 60, 90, 180, 365]}
    save_table(second_curve, "second_order_curve")
    plot_second_order(second_curve, repeat)
    # Landmark: look only at customers who got past the first possible lapse day.
    survivors = table[table["duration_days"] > config.CHURN_DAYS]
    survivors_fit = KaplanMeierFitter().fit(survivors["duration_days"], survivors["event"])
    save_table(curve, "survival_curve")
    save_table(segments, "survival_by_segment")
    save_table(cox_table, "survival_cox_results")
    save_table(fit_cox_by_period(table), "survival_cox_by_period")
    save_table(pd.DataFrame(sensitivity), "survival_churn_window_sensitivity")
    plot_survival(table)
    save_metrics({"customers": len(table), "events": int(table["event"].sum()),
                  "censored_share": 1 - table["event"].mean(),
                  "median_survival_days": overall.median_survival_time_,
                  "survival_90d": float(overall.predict(90)), "survival_180d": float(overall.predict(180)),
                  "survival_365d": float(overall.predict(365)),
                  "customers_past_day_90": len(survivors),
                  "median_survival_days_if_past_day_90": survivors_fit.median_survival_time_,
                  "median_days_to_second_order": second_fit.median_survival_time_, **repeat,
                  **cox_scores}, "survival")
    log.info("%.0f%% lapse right after order 1; Cox test concordance %.3f",
             100 * (1 - overall.predict(config.CHURN_DAYS)), cox_scores["cox_concordance_test"])
