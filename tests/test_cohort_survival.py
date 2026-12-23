"""Cohort and survival calculations against hand-calculated answers."""
import pandas as pd
import pytest

from src.cohort_analysis import calculate_cohorts_in_pandas
from src.survival_analysis import build_second_order_table, build_survival_table

END = pd.Timestamp("2011-01-31")


def test_cohort_retention_by_hand(tiny_orders):
    retention = calculate_cohorts_in_pandas(tiny_orders)
    assert retention.loc["2010-01", 1] == pytest.approx(0.5)  # customer 1 returned in Feb, customer 2 did not
    assert retention.loc["2010-02", 1] == pytest.approx(1.0)


def test_lapse_event_and_duration(tiny_orders):
    table = build_survival_table(tiny_orders, END, 90).set_index("customer_id")
    # Customer 1: last order before the long gap is 20 Feb (day 46), lapse is noticed 90 days later.
    assert table.loc[1, ["event", "duration_days"]].tolist() == [1, 136]
    assert table.loc[2, ["event", "duration_days"]].tolist() == [1, 90]
    # Customer 4 joined 42 days before the end: not lapsed yet, so censored.
    assert table.loc[4, ["event", "duration_days"]].tolist() == [0, 42]


def test_first_lapse_counts_even_if_customer_returns():
    orders = pd.DataFrame({"customer_id": [1, 1], "order_date": pd.to_datetime(["2010-01-01", "2010-12-01"])})
    table = build_survival_table(orders, END, 90)
    assert table[["event", "duration_days"]].iloc[0].tolist() == [1, 90]


def test_gap_of_exactly_90_days_is_not_a_lapse():
    orders = pd.DataFrame({"customer_id": [1, 1], "order_date": pd.to_datetime(["2010-10-05", "2011-01-03"])})
    assert build_survival_table(orders, END, 90)["event"].iloc[0] == 0


def test_second_order_time(tiny_orders):
    table = build_second_order_table(tiny_orders, END).set_index("customer_id")
    assert table.loc[1, ["event", "duration_days"]].tolist() == [1, 36]
    assert table.loc[2, "event"] == 0
