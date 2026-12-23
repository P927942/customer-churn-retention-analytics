"""Cleaning rules, checked on tiny examples."""
import pandas as pd

from src import config
from src.data_cleaning import (clean_transactions, find_repeated_records, match_cancellations,
                               match_manual_reversals)
from src.data_validation import validate


def make_lines(rows):
    """Build raw invoice lines from short tuples."""
    table = pd.DataFrame(rows, columns=["invoice_no", "stock_code", "quantity", "unit_price", "invoice_ts",
                                        "customer_id", "source_sheet"])
    table["invoice_ts"] = pd.to_datetime(table["invoice_ts"], format="ISO8601")
    return table.assign(description="item", country="United Kingdom")


SECOND = config.RAW_SHEETS[1]


def test_cancellation_removes_latest_matching_purchase():
    lines = make_lines([("1", "10001", 5, 2.0, "2011-01-01", 7, SECOND), ("2", "10001", 5, 2.0, "2011-01-05", 7, SECOND),
                        ("C3", "10001", -5, 2.0, "2011-01-06", 7, SECOND)])
    assert match_cancellations(lines) == {1, 2}


def test_cancellation_before_purchase_is_not_matched():
    lines = make_lines([("C1", "10001", -5, 2.0, "2011-01-01", 7, SECOND), ("2", "10001", 5, 2.0, "2011-01-05", 7, SECOND)])
    assert match_cancellations(lines) == set()


def test_manual_reversal_needs_same_value_and_short_delay():
    lines = make_lines([("1", "22502", 60, 649.5, "2011-06-10 15:28", 7, SECOND), ("C2", "M", -1, 38970.0, "2011-06-10 15:31", 7, SECOND),
                        ("3", "22502", 1, 50.0, "2011-01-01", 8, SECOND), ("C4", "M", -1, 50.0, "2011-06-01", 8, SECOND)])
    assert match_manual_reversals(lines) == {0, 1}


def test_full_cleaning_rules():
    raw = make_lines([
        ("1", "10001", 1, 3.0, "2010-12-02", 1, config.RAW_SHEETS[0]), ("1", "10001", 1, 3.0, "2010-12-02", 1, SECOND),  # overlap
        ("2", "10002", 1, 3.0, "2011-01-02", 1, SECOND), ("2", "10002", 1, 3.0, "2011-01-02", 1, SECOND),  # duplicate
        ("3", "10003", 1, 3.0, "2011-01-02", None, SECOND), ("4", "POST", 1, 3.0, "2011-01-02", 1, SECOND),
        ("5", "10004", 1, 0.0, "2011-01-02", 1, SECOND), ("C6", "10002", -4, 3.0, "2011-02-02", 1, SECOND)])  # partial refund
    sales, refunds, log = clean_transactions(raw)
    assert sales["invoice_no"].tolist() == ["1", "2"]
    assert refunds["line_revenue"].tolist() == [-12.0]
    assert log["rows_removed"].sum() == len(raw) - len(sales)


def test_validation_detects_bad_rows():
    raw = make_lines([("1", "10001", 1, 3.0, "2011-01-02", 1, SECOND), ("C2", "10001", -9, 3.0, "2011-01-03", 1, SECOND)])
    sales, refunds, _ = clean_transactions(raw)
    assert (validate(sales, refunds)["status"] == "PASS").all()
    assert (validate(sales.assign(unit_price=-1), refunds)["status"] == "FAIL").any()


def test_overlap_removes_only_proven_copies():
    first = config.RAW_SHEETS[0]
    raw = make_lines([
        ("1", "10001", 1, 3.0, "2010-12-02", 1, first), ("1", "10001", 1, 3.0, "2010-12-02", 1, first),  # twice here...
        ("2", "10002", 5, 3.0, "2010-12-03", None, first),                                               # copy, no customer ID
        ("3", "10003", 1, 3.0, "2010-12-04", 1, first),                                                  # exists only here
        ("1", "10001", 1, 3.0, "2010-12-02", 1, SECOND),                                                 # ...but once there
        ("2", "10002", 5, 3.0, "2010-12-03", None, SECOND)])
    repeated, first_only, second_only = find_repeated_records(raw)
    assert sorted(repeated) == [0, 2]
    assert (first_only, second_only) == (2, 0)
