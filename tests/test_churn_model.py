"""Leakage and probability checks for the churn model."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sklearn.base import BaseEstimator, ClassifierMixin

from src import config
from src import churn_model
from src.churn_model import add_label, add_to_log_odds, build_features, evaluate, seasonal_shift

CUTOFF = pd.Timestamp("2010-02-28")
CUSTOMERS = pd.DataFrame({"customer_id": [1, 2, 3, 4], "market": "UK"})


def test_future_orders_never_change_features(tiny_orders):
    changed = tiny_orders.copy()
    changed.loc[changed["order_date"] > CUTOFF, "revenue"] = 999_999
    pd.testing.assert_frame_equal(build_features(tiny_orders, CUSTOMERS, CUTOFF),
                                  build_features(changed, CUSTOMERS, CUTOFF))


def test_label_looks_only_at_the_next_90_days(tiny_orders):
    labels = add_label(build_features(tiny_orders, CUSTOMERS, CUTOFF), tiny_orders).set_index("customer_id")
    assert labels["lapsed_next_90d"].to_dict() == {1: 1, 2: 1, 3: 0}


def test_label_window_must_fit_inside_the_data(tiny_orders):
    features = build_features(tiny_orders, CUSTOMERS, CUTOFF).assign(cutoff=config.SNAPSHOT_DATE)
    with pytest.raises(ValueError):
        add_label(features, tiny_orders)


def test_training_labels_end_before_the_test_period():
    assert max(config.TRAIN_CUTOFFS) + pd.Timedelta(days=config.CHURN_DAYS) <= config.TEST_CUTOFF
    assert config.TEST_CUTOFF + pd.Timedelta(days=config.CHURN_DAYS) == config.SNAPSHOT_DATE


def test_seasonal_shift_fixes_average_and_keeps_ranking():
    predicted, actual = np.array([0.1, 0.3, 0.5, 0.7]), np.array([0, 1, 1, 1])
    shifted = add_to_log_odds(predicted, seasonal_shift(actual, predicted))
    assert shifted.mean() == pytest.approx(0.75, abs=1e-6)
    assert (np.argsort(shifted) == np.argsort(predicted)).all()


def test_metrics_for_a_perfect_model():
    result = evaluate(np.array([0, 1] * 10), np.array([0.0, 1.0] * 10), 0.5)
    assert result["roc_auc"] == result["precision"] == result["recall"] == 1.0
    assert result["brier"] == 0.0


class RecordingModel(BaseEstimator, ClassifierMixin):
    """A fake model that remembers its training customers. order_days holds the customer number here."""

    def fit(self, features, labels):
        self.seen_, self.classes_ = set(features["order_days"]), np.array([0, 1])
        return self

    def predict(self, features):
        return np.zeros(len(features))

    def predict_proba(self, features):
        assert not self.seen_ & set(features["order_days"]), "a customer was predicted by a model that saw them"
        return np.column_stack([np.full(len(features), 0.5)] * 2)


def make_labelled_rows():
    """50 customers at 3 cutoffs with random labels."""
    rows = pd.DataFrame([(c, d) for d in pd.to_datetime(["2010-06-12", "2010-09-10", "2010-12-09"]) for c in range(50)],
                        columns=["customer_id", "cutoff"])
    labels = np.random.default_rng(1).integers(0, 2, len(rows))
    return rows.assign(lapsed_next_90d=labels, **{name: rows["customer_id"] for name in churn_model.FEATURES})


def test_calibration_never_uses_predictions_for_training_customers():
    data, season = make_labelled_rows(), pd.Timestamp("2010-09-10")
    churn_model.learn_seasonal_shift(RecordingModel(), data, season)   # RecordingModel raises if this is violated
    churn_model.shift_without_season(RecordingModel(), data, season)


def test_test_period_is_not_used_to_learn_the_correction():
    source = Path(churn_model.__file__).read_text(encoding="utf-8")
    assert "learn_seasonal_shift(fitted[winner], train, autumn)" in source
    assert config.TEST_CUTOFF not in config.TRAIN_CUTOFFS
