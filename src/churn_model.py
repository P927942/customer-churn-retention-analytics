"""Stage 9 - predict which ACTIVE customers will place no order in the next 90 days.

How we avoid leaking the future:
  * features use only orders on or before the cutoff date;
  * the label looks only at the 90 days after the cutoff;
  * the test cutoff is later than every training cutoff, and training labels end before it starts.
"""
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (average_precision_score, brier_score_loss, f1_score,
                             precision_score, recall_score, roc_auc_score)
from sklearn.model_selection import GroupKFold, cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from src import config, plot_style as style
from src.sql_layer import query
from src.utils import get_logger, save_metrics, save_parquet, save_table

log = get_logger("churn_model")

MIN_BRIER_GAIN = 0.002  # smaller differences are treated as a tie
FEATURES = ["recency_days", "tenure_days", "order_days", "orders_last_90d", "orders_last_180d",
            "log_revenue", "log_revenue_last_90d", "log_avg_order_value", "avg_gap_days",
            "recency_to_gap_ratio", "avg_distinct_products", "is_uk"]


def build_features(order_days, customers, cutoff):
    """One row per customer active at the cutoff (last order at most CHURN_DAYS days before it)."""
    known = order_days[order_days["order_date"] <= cutoff].copy()
    known["days_ago"] = (cutoff - known["order_date"]).dt.days
    known["is_last_90d"] = known["days_ago"] < 90
    known["is_last_180d"] = known["days_ago"] < 180
    known["revenue_last_90d"] = known["revenue"].where(known["is_last_90d"], 0)
    table = known.groupby("customer_id").agg(
        recency_days=("days_ago", "min"), tenure_days=("days_ago", "max"), order_days=("days_ago", "size"),
        orders_last_90d=("is_last_90d", "sum"), orders_last_180d=("is_last_180d", "sum"),
        revenue=("revenue", "sum"), revenue_last_90d=("revenue_last_90d", "sum"),
        avg_distinct_products=("distinct_products", "mean")).reset_index()
    table = table[table["recency_days"] <= config.CHURN_DAYS].copy()

    # Average days between orders. One-time buyers have no gap, so we use the churn window.
    repeat_orders = (table["order_days"] - 1).clip(lower=1)
    gap = (table["tenure_days"] - table["recency_days"]) / repeat_orders
    table["avg_gap_days"] = gap.where(table["order_days"] > 1, config.CHURN_DAYS)
    table["recency_to_gap_ratio"] = table["recency_days"] / table["avg_gap_days"].clip(lower=1)
    # Logs stop a few very large customers from dominating the model.
    table["log_revenue"] = np.log1p(table["revenue"])
    table["log_revenue_last_90d"] = np.log1p(table["revenue_last_90d"])
    table["log_avg_order_value"] = np.log1p(table["revenue"] / table["order_days"])
    table = table.merge(customers[["customer_id", "market"]], on="customer_id")
    table["is_uk"] = (table["market"] == "UK").astype(int)
    table["cutoff"] = cutoff
    return table


def add_label(features, order_days):
    """lapsed_next_90d = 1 when the customer has no order in the 90 days after the cutoff."""
    cutoff = features["cutoff"].iloc[0]
    window_end = cutoff + pd.Timedelta(days=config.CHURN_DAYS)
    if window_end > config.SNAPSHOT_DATE:
        raise ValueError(f"Label window for {cutoff.date()} ends after the data does")
    buyers = order_days.loc[order_days["order_date"].between(cutoff + pd.Timedelta(days=1), window_end),
                            "customer_id"].unique()
    return features.assign(lapsed_next_90d=(~features["customer_id"].isin(buyers)).astype(int))


def make_models():
    """The candidate models, from very simple to flexible."""
    return {
        "Recency only (baseline)": LogisticRegression(),
        "Logistic regression": make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000)),
        "Gradient boosting": HistGradientBoostingClassifier(
            max_iter=150, learning_rate=0.05, max_leaf_nodes=8, min_samples_leaf=40,
            l2_regularization=1.0, random_state=config.RANDOM_SEED),
    }


def columns_for(model_name):
    """The baseline sees one feature only; the other models see everything."""
    return ["recency_days"] if "baseline" in model_name else FEATURES


def calibration_table(actual, predicted, groups=10):
    """Compare average predicted risk with the actual lapse rate in equal-sized groups."""
    table = pd.DataFrame({"actual": actual, "predicted": predicted})
    table["risk_group"] = pd.qcut(table["predicted"].rank(method="first"), groups, labels=False) + 1
    return table.groupby("risk_group").agg(customers=("actual", "size"), predicted_rate=("predicted", "mean"),
                                           actual_rate=("actual", "mean")).reset_index()


def calibration_error(actual, predicted):
    """Average gap between predicted and actual lapse rate over 10 equal-sized risk groups."""
    groups = calibration_table(np.asarray(actual), np.asarray(predicted))
    return np.average((groups["predicted_rate"] - groups["actual_rate"]).abs(), weights=groups["customers"])


def evaluate(actual, predicted, threshold):
    """All metrics for one model."""
    decision = predicted >= threshold
    return {"roc_auc": roc_auc_score(actual, predicted), "pr_auc": average_precision_score(actual, predicted),
            "precision": precision_score(actual, decision, zero_division=0),
            "recall": recall_score(actual, decision), "f1": f1_score(actual, decision),
            "brier": brier_score_loss(actual, predicted),
            "calibration_error": calibration_error(actual, predicted), "threshold": threshold}


def best_f1_threshold(actual, predicted):
    """Pick the cut-off that maximises F1. Called on training folds only, never on the test set."""
    thresholds = np.arange(0.10, 0.91, 0.01)
    return float(thresholds[np.argmax([f1_score(actual, predicted >= value) for value in thresholds])])


def bootstrap_auc_interval(actual, predicted, repeats=1000):
    """95% confidence interval for ROC-AUC: recompute it on random resamples of the test customers."""
    random = np.random.default_rng(config.RANDOM_SEED)
    actual, predicted = np.asarray(actual), np.asarray(predicted)
    scores = [roc_auc_score(actual[rows], predicted[rows])
              for rows in random.integers(0, len(actual), (repeats, len(actual)))]
    return [float(value) for value in np.percentile(scores, [2.5, 97.5])]


def compare_models(train, test):
    """Cross-validate on training data, choose the winner there, then test once on the later period."""
    # The same customer appears at several cutoffs. GroupKFold keeps them inside one fold.
    folds = GroupKFold(n_splits=5)
    rows, test_predictions, fitted = [], {}, {}
    base_rate = train["lapsed_next_90d"].mean()
    for name, data in [("cross-validation", train), ("test", test)]:
        constant = np.full(len(data), base_rate)
        rows.append({"model": "Constant rate (baseline)", "data": name,
                     **evaluate(data["lapsed_next_90d"], constant, 0.5)})
    for name, model in make_models().items():
        columns = columns_for(name)
        out_of_fold = cross_val_predict(model, train[columns], train["lapsed_next_90d"], cv=folds,
                                        groups=train["customer_id"], method="predict_proba")[:, 1]
        threshold = best_f1_threshold(train["lapsed_next_90d"], out_of_fold)
        fitted[name] = model.fit(train[columns], train["lapsed_next_90d"])
        test_predictions[name] = model.predict_proba(test[columns])[:, 1]
        rows.append({"model": name, "data": "cross-validation",
                     **evaluate(train["lapsed_next_90d"], out_of_fold, threshold)})
        rows.append({"model": name, "data": "test",
                     **evaluate(test["lapsed_next_90d"], test_predictions[name], threshold)})
    results = pd.DataFrame(rows)
    # We compare Brier scores, because the money calculations need accurate PROBABILITIES.
    # A complex model must win by a clear margin; otherwise we keep the easier-to-explain one.
    validation = results[(results["data"] == "cross-validation") & ~results["model"].str.contains("baseline")]
    brier = validation.set_index("model")["brier"]
    is_clearly_better = brier["Logistic regression"] - brier["Gradient boosting"] > MIN_BRIER_GAIN
    winner = "Gradient boosting" if is_clearly_better else "Logistic regression"
    return results, winner, fitted, test_predictions


def check_winter_season(labelled):
    """Extra check: train only on earlier cutoffs and predict December 2010 to March 2011.

    This shows how wrong the risk LEVEL can be when the model has never seen a winter.
    """
    cutoff = pd.Timestamp("2010-12-09")
    past = labelled[labelled["cutoff"] < cutoff]
    winter = labelled[labelled["cutoff"] == cutoff]
    model = make_models()["Logistic regression"].fit(past[FEATURES], past["lapsed_next_90d"])
    predicted = model.predict_proba(winter[FEATURES])[:, 1]
    return {"winter_actual_rate": winter["lapsed_next_90d"].mean(), "winter_predicted_rate": predicted.mean(),
            "winter_roc_auc": roc_auc_score(winter["lapsed_next_90d"], predicted)}


def add_to_log_odds(probabilities, shift):
    """Move all risks up or down together. The ranking of customers does not change."""
    log_odds = np.log(probabilities / (1 - probabilities))
    return 1 / (1 + np.exp(-(log_odds + shift)))


def seasonal_shift(actual, predicted):
    """Find the log-odds shift that makes the average prediction equal the actual rate."""
    low, high = -5.0, 5.0
    for _ in range(40):  # bisection: halve the search interval until the averages match
        middle = (low + high) / 2
        if add_to_log_odds(predicted, middle).mean() < np.mean(actual):
            low = middle
        else:
            high = middle
    return middle


def predict_out_of_fold(model, data):
    """Predict every row with a model that never saw this customer.

    Customers are split into 5 groups. Each group is predicted by a model trained on the other 4.
    Predictions on training rows would look too good, so a correction must not be learned from them.
    """
    return cross_val_predict(clone(model), data[FEATURES], data["lapsed_next_90d"], cv=GroupKFold(n_splits=5),
                             groups=data["customer_id"], method="predict_proba")[:, 1]


def learn_seasonal_shift(model, training_data, season_cutoff):
    """Learn last year's error for one season from OUT-OF-FOLD predictions.

    Returns (shift, F1 threshold after the shift, actual labels, out-of-fold predictions).
    """
    in_season = (training_data["cutoff"] == season_cutoff).to_numpy()
    actual = training_data.loc[in_season, "lapsed_next_90d"].to_numpy()
    predicted = predict_out_of_fold(model, training_data)[in_season]
    shift = seasonal_shift(actual, predicted)
    return shift, best_f1_threshold(actual, add_to_log_odds(predicted, shift)), actual, predicted


def shift_without_season(model, training_data, season_cutoff):
    """Stricter check: predict the season with models that saw neither the season nor the customer."""
    in_season = (training_data["cutoff"] == season_cutoff).to_numpy()
    predicted = np.full(len(training_data), np.nan)
    folds = GroupKFold(n_splits=5).split(training_data, groups=training_data["customer_id"])
    for other_rows, fold_rows in folds:
        other = training_data.iloc[other_rows]
        other = other[other["cutoff"] != season_cutoff]
        held_out = fold_rows[in_season[fold_rows]]
        fitted = clone(model).fit(other[FEATURES], other["lapsed_next_90d"])
        predicted[held_out] = fitted.predict_proba(training_data.iloc[held_out][FEATURES])[:, 1]
    return seasonal_shift(training_data.loc[in_season, "lapsed_next_90d"], predicted[in_season])


def bootstrap_calibration_gain(season_actual, season_predicted, test_actual, test_raw, repeats=500):
    """95% intervals for the improvement. Both the learning season and the test set are resampled."""
    random = np.random.default_rng(config.RANDOM_SEED)
    test_actual = np.asarray(test_actual)
    brier_gain, error_gain = [], []
    for _ in range(repeats):
        season_rows = random.integers(0, len(season_actual), len(season_actual))
        rows = random.integers(0, len(test_actual), len(test_actual))
        shift = seasonal_shift(season_actual[season_rows], season_predicted[season_rows])
        before, after = test_raw[rows], add_to_log_odds(test_raw[rows], shift)
        brier_gain.append(brier_score_loss(test_actual[rows], before) - brier_score_loss(test_actual[rows], after))
        error_gain.append(calibration_error(test_actual[rows], before) - calibration_error(test_actual[rows], after))
    return {"brier_gain_95ci": np.percentile(brier_gain, [2.5, 97.5]).tolist(),
            "calibration_error_gain_95ci": np.percentile(error_gain, [2.5, 97.5]).tolist()}


def plot_model_results(calibration, corrected, importance):
    """Calibration before and after the seasonal correction, and permutation importance."""
    figure, (left, right) = plt.subplots(1, 2, figsize=(12, 4.3))
    left.plot([0, 100], [0, 100], color=style.GREY, linestyle="--", linewidth=1)
    left.plot(calibration["predicted_rate"] * 100, calibration["actual_rate"] * 100, color=style.ORANGE,
              marker="o", label="Before seasonal correction")
    left.plot(corrected["predicted_rate"] * 100, corrected["actual_rate"] * 100, color=style.BLUE,
              marker="o", label="After seasonal correction")
    left.legend(loc="upper left")
    left.set(title="Calibration on the unseen test period", xlabel="Predicted lapse risk (%)",
             ylabel="Actual lapse rate (%)", xlim=(0, 100), ylim=(0, 100))
    left.text(80, 74, "perfect line", color=style.MUTED, fontsize=9)
    top = importance.head(8).iloc[::-1]
    right.barh(top["feature"], top["auc_drop"], color=style.BLUE, height=0.6)
    right.set(title="What the model relies on", xlabel="Loss of ROC-AUC when the feature is shuffled")
    right.grid(axis="y", visible=False)
    style.save_figure(figure, "08_churn_model")


def run():
    """Train, evaluate, then score customers who are active at the snapshot date."""
    order_days, customers = query("SELECT * FROM order_days"), query("SELECT * FROM customer_summary")
    labelled = pd.concat([add_label(build_features(order_days, customers, cutoff), order_days)
                          for cutoff in config.TRAIN_CUTOFFS + [config.TEST_CUTOFF]], ignore_index=True)
    train = labelled[labelled["cutoff"] < config.TEST_CUTOFF]
    test = labelled[labelled["cutoff"] == config.TEST_CUTOFF]
    results, winner, fitted, test_predictions = compare_models(train, test)
    raw_test = test_predictions[winner]
    calibration = calibration_table(test["lapsed_next_90d"].to_numpy(), raw_test)
    # The shift is learned from out-of-fold predictions for autumn 2010 (training data only).
    # It is then applied once to autumn 2011, which played no part in learning it.
    autumn = pd.Timestamp("2010-09-10")
    autumn_shift, threshold, autumn_actual, autumn_predicted = learn_seasonal_shift(fitted[winner], train, autumn)
    corrected_test = add_to_log_odds(raw_test, autumn_shift)
    corrected = calibration_table(test["lapsed_next_90d"].to_numpy(), corrected_test)
    corrected_metrics = evaluate(test["lapsed_next_90d"], corrected_test, threshold)
    strict_shift = shift_without_season(fitted[winner], train, autumn)
    strict_metrics = evaluate(test["lapsed_next_90d"], add_to_log_odds(raw_test, strict_shift), threshold)
    calibration_gain = bootstrap_calibration_gain(autumn_actual, autumn_predicted, test["lapsed_next_90d"], raw_test)
    shuffled = permutation_importance(fitted[winner], test[FEATURES], test["lapsed_next_90d"],
                                      scoring="roc_auc", n_repeats=10, random_state=config.RANDOM_SEED)
    importance = pd.DataFrame({"feature": FEATURES, "auc_drop": shuffled.importances_mean}
                              ).sort_values("auc_drop", ascending=False)
    base_rates = labelled.groupby("cutoff")["lapsed_next_90d"].agg(["size", "mean"]).reset_index()
    base_rates.columns = ["cutoff", "active_customers", "lapse_rate"]
    for table, name in [(results, "churn_model_comparison"), (calibration, "churn_calibration"),
                        (corrected, "churn_calibration_corrected"),
                        (importance, "churn_feature_importance"), (base_rates, "churn_rate_by_cutoff")]:
        save_table(table, name)
    plot_model_results(calibration, corrected, importance)

    # Final scoring: use every labelled period, because more recent data helps.
    final_model = make_models()[winner].fit(labelled[FEATURES], labelled["lapsed_next_90d"])
    current = build_features(order_days, customers, config.SNAPSHOT_DATE)
    current["churn_probability_raw"] = final_model.predict_proba(current[FEATURES])[:, 1]
    # The next 90 days are a winter, so we use the out-of-fold error for LAST winter as the correction.
    # This winter correction cannot be tested: no later winter exists in the data.
    shift, *_ = learn_seasonal_shift(final_model, labelled, pd.Timestamp("2010-12-09"))
    current["churn_probability"] = add_to_log_odds(current["churn_probability_raw"].to_numpy(), shift)
    if winner == "Logistic regression":  # coefficients are readable only for this model
        coefficients = pd.DataFrame({"feature": FEATURES, "coefficient": final_model[-1].coef_[0]})
        save_table(coefficients.sort_values("coefficient"), "churn_logistic_coefficients")
    save_parquet(current.drop(columns=["cutoff"]), config.PROCESSED_DIR / "churn_scores.parquet")

    winner_test = results[(results["model"] == winner) & (results["data"] == "test")].iloc[0]
    save_metrics({"selected_model": winner, "train_rows": len(train), "test_rows": len(test),
                  "train_lapse_rate": train["lapsed_next_90d"].mean(),
                  "test_lapse_rate": test["lapsed_next_90d"].mean(),
                  "test_metrics": winner_test.drop(["model", "data"]).to_dict(),
                  "test_roc_auc_95ci": bootstrap_auc_interval(test["lapsed_next_90d"], test_predictions[winner]),
                  "test_top_decile_lift": calibration["actual_rate"].iloc[-1] / test["lapsed_next_90d"].mean(),
                  "autumn_log_odds_shift": autumn_shift,
                  "test_metrics_after_seasonal_correction": corrected_metrics, **calibration_gain,
                  "strict_autumn_log_odds_shift": strict_shift, "test_metrics_strict_correction": strict_metrics,
                  **check_winter_season(labelled), "winter_log_odds_shift": shift, "scored_customers": len(current),
                  "mean_churn_probability_raw": current["churn_probability_raw"].mean(),
                  "mean_churn_probability": current["churn_probability"].mean()}, "churn_model")
    log.info("Selected %s: test ROC-AUC %.3f, PR-AUC %.3f", winner, winner_test["roc_auc"], winner_test["pr_auc"])
