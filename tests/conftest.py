"""Shared test settings: make 'src' importable and skip output tests before the first pipeline run."""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src import config  # noqa: E402


@pytest.fixture(scope="session")
def pipeline_outputs():
    """Tests that use this fixture need the finished pipeline."""
    if not (config.METRICS_DIR / "retention.json").exists() or not config.WAREHOUSE_PATH.exists():
        pytest.skip("Run 'python run_pipeline.py' first")


@pytest.fixture
def tiny_orders():
    """Four customers small enough to check by hand. The last day of this mini world is 2011-01-31."""
    rows = [(1, "2010-01-05", 100.0), (1, "2010-02-10", 50.0), (1, "2010-02-20", 50.0),  # returns, then lapses
            (2, "2010-01-20", 30.0),                                                     # one order only
            (3, "2010-02-01", 80.0), (3, "2010-03-15", 20.0),                            # returns in month 1
            (4, "2010-12-20", 10.0)]                                                     # too new to know
    table = pd.DataFrame(rows, columns=["customer_id", "order_date", "revenue"])
    table["order_date"] = pd.to_datetime(table["order_date"])
    table["distinct_products"] = 1
    return table
