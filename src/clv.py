"""Stage 8 - customer lifetime value with the (M)BG/NBD and Gamma-Gamma models.

BG/NBD predicts HOW MANY future orders a customer makes.
Gamma-Gamma predicts HOW MUCH an average order is worth.

BG/NBD assumes nobody leaves after the first order, so one-time buyers always look alive.
The "modified" version (MBG/NBD, Batislam et al. 2007) allows leaving after the first order.
In the formulas the only change is one extra "chance to leave". The code calls it extra_chance:
0 = BG/NBD, 1 = MBG/NBD. We fit both and keep the one with the better holdout error.
Both are short formulas, so we write them here instead of using an unmaintained library.

Symbols used in the papers (Fader, Hardie, Lee 2005):
  x (frequency) = repeat orders, t_x (recency) = age at last order, T (age) = days observed.
"""
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import betaln, gammaln, hyp2f1

from src import config, plot_style as style
from src.sql_layer import query
from src.utils import get_logger, save_metrics, save_parquet, save_table

log = get_logger("clv")
MODEL_VARIANTS = {"BG/NBD": 0, "MBG/NBD": 1}
DAYS_PER_WEEK = 7.0
WEEKS_PER_MONTH = 52.18 / 12


def summarise_customers(order_days, end_date):
    """Build frequency, recency, age (in weeks) and average order value up to end_date."""
    known = order_days[order_days["order_date"] <= end_date]
    summary = known.groupby("customer_id").agg(first=("order_date", "min"), last=("order_date", "max"),
                                               orders=("order_date", "size"), revenue=("revenue", "sum"))
    summary["frequency"] = summary["orders"] - 1
    summary["recency"] = (summary["last"] - summary["first"]).dt.days / DAYS_PER_WEEK
    summary["age"] = (end_date - summary["first"]).dt.days / DAYS_PER_WEEK
    summary["avg_order_value"] = summary["revenue"] / summary["orders"]
    return summary.reset_index()


def bgnbd_negative_log_likelihood(log_parameters, frequency, recency, age, extra_chance):
    """How badly the parameters explain the data (lower is better). Parameters are logged to stay > 0."""
    r, alpha, a, b = np.exp(log_parameters)
    part_1 = gammaln(r + frequency) - gammaln(r) + r * np.log(alpha)
    chances = frequency + extra_chance  # how many times the customer could have left
    part_2 = betaln(a, b + chances) - betaln(a, b)
    still_active = -(r + frequency) * np.log(alpha + age)
    # With zero chances to leave, the customer must still be active.
    died = np.log(a) - np.log(b + np.maximum(chances, 1) - 1) - (r + frequency) * np.log(alpha + recency)
    last_part = np.where(chances > 0, np.logaddexp(still_active, died), still_active)
    return -np.mean(part_1 + part_2 + last_part)


def fit_bgnbd(frequency, recency, age, extra_chance=0):
    """Find the four parameters by maximum likelihood. extra_chance=1 gives MBG/NBD."""
    data = tuple(np.asarray(values, dtype=float) for values in (frequency, recency, age))
    result = minimize(bgnbd_negative_log_likelihood, x0=np.zeros(4), args=(*data, extra_chance),
                      method="L-BFGS-B",
                      bounds=[(-8, 8)] * 4)
    if not result.success:
        raise RuntimeError(f"BG/NBD did not converge: {result.message}")
    parameters = dict(zip(["r", "alpha", "a", "b"], np.exp(result.x)))
    return {**parameters, "extra_chance": extra_chance}


def probability_alive(parameters, frequency, recency, age):
    """Probability that the customer is still active at the end of the observed period."""
    r, alpha, a, b = (parameters[name] for name in ["r", "alpha", "a", "b"])
    chances = frequency + parameters["extra_chance"]
    odds_dead = (a / (b + np.maximum(chances, 1) - 1)
                 * ((alpha + age) / (alpha + recency)) ** (r + frequency))
    return np.where(chances > 0, 1 / (1 + odds_dead), 1.0)


def expected_orders(parameters, future_weeks, frequency, recency, age):
    """Expected number of orders in the next future_weeks for each customer."""
    r, alpha, a, b = (parameters[name] for name in ["r", "alpha", "a", "b"])
    growth = ((alpha + age) / (alpha + age + future_weeks)) ** (r + frequency)
    chances = frequency + parameters["extra_chance"]
    series = hyp2f1(r + frequency, b + chances, a + b + chances - 1,
                    future_weeks / (alpha + age + future_weeks))
    if_alive = (a + b + chances - 1) / (a - 1) * (1 - growth * series)
    return if_alive * probability_alive(parameters, frequency, recency, age)


def gamma_gamma_negative_log_likelihood(log_parameters, orders, avg_value):
    """How badly p, q, v explain the average order values (lower is better)."""
    p, q, v = np.exp(log_parameters)
    return -np.mean(gammaln(p * orders + q) - gammaln(p * orders) - gammaln(q) + q * np.log(v)
                    + (p * orders - 1) * np.log(avg_value) + p * orders * np.log(orders)
                    - (p * orders + q) * np.log(orders * avg_value + v))


def fit_gamma_gamma(orders, avg_value):
    """Find the three Gamma-Gamma parameters by maximum likelihood."""
    orders, avg_value = np.asarray(orders, dtype=float), np.asarray(avg_value, dtype=float)
    start = np.log([1.0, 3.0, 2 * avg_value.mean()])
    result = minimize(gamma_gamma_negative_log_likelihood, start, args=(orders, avg_value),
                      method="L-BFGS-B", bounds=[(-5, 12)] * 3)
    if not result.success:
        raise RuntimeError(f"Gamma-Gamma did not converge: {result.message}")
    return dict(zip(["p", "q", "v"], np.exp(result.x)))


def expected_order_value(parameters, orders, avg_value):
    """Blend of the customer's own average and the overall average.

    Few orders -> trust the overall average more. Many orders -> trust the customer more.
    """
    p, q, v = parameters["p"], parameters["q"], parameters["v"]
    own_weight = p * orders / (p * orders + q - 1)
    overall_average = p * v / (q - 1)
    return own_weight * avg_value + (1 - own_weight) * overall_average


def predict_clv(summary, orders_model, value_model, months=config.CLV_HORIZON_MONTHS):
    """Add p_alive, expected revenue (raw and calibrated) and discounted CLV to the summary table.

    summary needs a calibration_factor column (1.0 means no correction).
    """
    result = summary.copy()
    history = (result["frequency"], result["recency"], result["age"])
    result["p_alive"] = probability_alive(orders_model, *history)
    result["expected_order_value"] = expected_order_value(value_model, result["orders"], result["avg_order_value"])
    result["expected_orders_12m"] = expected_orders(orders_model, months * WEEKS_PER_MONTH, *history)
    factor = result["calibration_factor"]
    result["raw_revenue_12m"] = result["expected_orders_12m"] * result["expected_order_value"]
    result["expected_revenue_12m"] = result["raw_revenue_12m"] * factor
    # Discounting: money received in month m is worth a little less than money received today.
    discounted_orders, previous = 0.0, 0.0
    for month in range(1, months + 1):
        cumulative = expected_orders(orders_model, month * WEEKS_PER_MONTH, *history)
        discounted_orders += (cumulative - previous) / (1 + config.ANNUAL_DISCOUNT_RATE) ** (month / 12)
        previous = cumulative
    result["discounted_revenue_12m"] = discounted_orders * result["expected_order_value"] * factor
    result["clv_12m_margin"] = result["discounted_revenue_12m"] * config.GROSS_MARGIN
    return result


def validate_on_holdout(order_days):
    """Fit on data up to June 2011, predict the next 180 days, and compare with simple baselines."""
    end = config.CLV_CALIBRATION_END
    summary = summarise_customers(order_days, end)
    horizon_days = (config.SNAPSHOT_DATE - end).days
    future = order_days[order_days["order_date"] > end].groupby("customer_id").agg(
        actual_orders=("order_date", "size"), actual_revenue=("revenue", "sum"))
    summary = summary.join(future, on="customer_id").fillna({"actual_orders": 0, "actual_revenue": 0})

    value_model = fit_gamma_gamma(summary["orders"], summary["avg_order_value"])
    order_value = expected_order_value(value_model, summary["orders"], summary["avg_order_value"])
    history = (summary["frequency"], summary["recency"], summary["age"])
    for name, extra_chance in MODEL_VARIANTS.items():
        orders_model = fit_bgnbd(*history, extra_chance)
        summary[f"orders_{name}"] = expected_orders(orders_model, horizon_days / DAYS_PER_WEEK, *history)
        summary[name] = summary[f"orders_{name}"] * order_value
    observed_days = (summary["age"] * DAYS_PER_WEEK).clip(lower=30)
    summary["baseline_past_spend_rate"] = summary["revenue"] / observed_days * horizon_days
    previous = order_days[order_days["order_date"].between(end - pd.Timedelta(days=horizon_days - 1), end)]
    summary["baseline_last_180_days"] = (summary["customer_id"]
                                         .map(previous.groupby("customer_id")["revenue"].sum()).fillna(0))
    rows = []
    actual = summary["actual_revenue"]
    top_count = round(len(summary) * 0.1)
    for method in [*MODEL_VARIANTS, "baseline_past_spend_rate", "baseline_last_180_days"]:
        error = summary[method] - actual
        top_customers = summary.nlargest(top_count, method).index
        rows.append({"method": method, "mae": error.abs().mean(), "rmse": np.sqrt((error ** 2).mean()),
                     "total_bias_pct": 100 * (summary[method].sum() / actual.sum() - 1),
                     "spearman": summary[method].corr(actual, method="spearman"),
                     "top_10pct_captured_revenue_pct": 100 * actual[top_customers].sum() / actual.sum()})
    return pd.DataFrame(rows), summary


def add_customer_group(summary, end_date):
    """Label customers by activity and by one-time / repeat. Used for calibration."""
    is_active = (end_date - summary["last"]).dt.days <= config.CHURN_DAYS
    summary["customer_group"] = (np.where(is_active, "Active", "Lapsed") + np.where(
        summary["frequency"] > 0, " repeat", " one-time").astype(object))
    return summary


def backtest_full_year(order_days, extra_chance):
    """Forecast 12 months from December 2010, compare with reality and return correction factors.

    A December forecast tends to be too high: the model has just seen the autumn peak and assumes
    a constant buying rate. Our final forecast also starts in December, so we correct it with
    factor = actual revenue / predicted revenue, separately for four customer groups.
    """
    end = config.FULL_YEAR_BACKTEST_CUTOFF
    summary = add_customer_group(summarise_customers(order_days, end), end)
    history = (summary["frequency"], summary["recency"], summary["age"])
    value_model = fit_gamma_gamma(summary["orders"], summary["avg_order_value"])
    summary["predicted_revenue"] = (
        expected_orders(fit_bgnbd(*history, extra_chance), 365 / DAYS_PER_WEEK, *history)
        * expected_order_value(value_model, summary["orders"], summary["avg_order_value"]))
    after = order_days[order_days["order_date"].between(end + pd.Timedelta(days=1), end + pd.Timedelta(days=365))]
    summary["actual_revenue"] = summary["customer_id"].map(after.groupby("customer_id")["revenue"].sum()).fillna(0)
    table = summary.groupby("customer_group").agg(
        customers=("customer_id", "size"), predicted_revenue=("predicted_revenue", "sum"),
        actual_revenue=("actual_revenue", "sum")).reset_index()
    table["calibration_factor"] = table["actual_revenue"] / table["predicted_revenue"]
    past_year = order_days[order_days["order_date"].between(end - pd.Timedelta(days=364), end)]["revenue"].sum()
    return table, table["actual_revenue"].sum() / past_year


def plot_validation(holdout, chosen_model):
    """Compare predicted and actual orders for customers grouped by past frequency."""
    groups = pd.cut(holdout["frequency"], [-1, 0, 1, 2, 4, 7, 12, 1000],
                    labels=["0", "1", "2", "3-4", "5-7", "8-12", "13+"])
    means = holdout.groupby(groups, observed=True)[["actual_orders", f"orders_{chosen_model}"]].mean()
    figure, axis = plt.subplots(figsize=(7.5, 4))
    positions = np.arange(len(means))
    axis.bar(positions - 0.2, means["actual_orders"], 0.37, color=style.GREY, label="Actual")
    axis.bar(positions + 0.2, means[f"orders_{chosen_model}"], 0.37, color=style.BLUE,
             label=f"Predicted ({chosen_model})")
    axis.set_xticks(positions, means.index)
    axis.set(title="180-day holdout: predicted vs actual orders per customer",
             xlabel="Repeat orders before June 2011", ylabel="Average orders in next 180 days")
    axis.grid(axis="x", visible=False)
    axis.legend()
    style.save_figure(figure, "07_clv_holdout_validation")


def run():
    """Validate the CLV model, then score every customer at the snapshot date."""
    order_days = query("SELECT * FROM order_days")
    comparison, holdout = validate_on_holdout(order_days)
    save_table(comparison, "clv_holdout_comparison")
    chosen_model = comparison[comparison["method"].isin(MODEL_VARIANTS)].nsmallest(1, "mae")["method"].item()
    plot_validation(holdout, chosen_model)

    summary = summarise_customers(order_days, config.SNAPSHOT_DATE)
    orders_model = fit_bgnbd(summary["frequency"], summary["recency"], summary["age"],
                             MODEL_VARIANTS[chosen_model])
    value_model = fit_gamma_gamma(summary["orders"], summary["avg_order_value"])
    backtest, repeat_spend_ratio = backtest_full_year(order_days, MODEL_VARIANTS[chosen_model])
    save_table(backtest, "clv_full_year_backtest")
    summary = add_customer_group(summary, config.SNAPSHOT_DATE)
    summary["calibration_factor"] = summary["customer_group"].map(
        backtest.set_index("customer_group")["calibration_factor"])
    result = predict_clv(summary, orders_model, value_model)
    result["historical_margin"] = result["revenue"] * config.GROSS_MARGIN
    save_parquet(result, config.PROCESSED_DIR / "clv.parquet")

    segments = query("SELECT customer_id, rfm_segment FROM rfm_segments").merge(result, on="customer_id")
    save_table(segments.groupby("rfm_segment").agg(
        customers=("customer_id", "size"), historical_revenue=("revenue", "sum"),
        expected_revenue_12m=("expected_revenue_12m", "sum"), avg_clv_12m_margin=("clv_12m_margin", "mean"),
        avg_p_alive=("p_alive", "mean")).reset_index().sort_values("expected_revenue_12m", ascending=False),
        "clv_by_segment")
    repeaters = summary[summary["frequency"] > 0]
    save_metrics({"chosen_model": chosen_model, "bgnbd_parameters": orders_model, "gamma_gamma_parameters": value_model,
                  "frequency_value_correlation": repeaters["frequency"].corr(repeaters["avg_order_value"]),
                  "frequency_value_spearman": repeaters["frequency"].corr(repeaters["avg_order_value"],
                                                                          method="spearman"),
                  "raw_expected_revenue_12m": result["raw_revenue_12m"].sum(),
                  "expected_revenue_12m": result["expected_revenue_12m"].sum(),
                  "backtest_actual_to_predicted": (backtest["actual_revenue"].sum()
                                                   / backtest["predicted_revenue"].sum()),
                  "repeat_spend_ratio_last_year": repeat_spend_ratio,
                  "clv_12m_margin_total": result["clv_12m_margin"].sum(),
                  "median_clv_12m_margin": result["clv_12m_margin"].median(),
                  "revenue_last_365_days": order_days.loc[order_days["order_date"] > config.SNAPSHOT_DATE
                                                          - pd.Timedelta(days=365), "revenue"].sum(),
                  "holdout": comparison.set_index("method").to_dict("index")}, "clv")
    log.info("Calibrated 12-month revenue: %.2f million GBP", result["expected_revenue_12m"].sum() / 1e6)
