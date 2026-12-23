"""Small helpers used by every stage: logging, saving files and talking to DuckDB."""
import json
import logging

import duckdb
import numpy as np
import pandas as pd

from src import config


def get_logger(name):
    """Return a logger that prints the time, the stage name and the message."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(name)-18s | %(message)s",
                        datefmt="%H:%M:%S")
    logging.getLogger("matplotlib").setLevel(logging.ERROR)  # hide chart library chatter
    return logging.getLogger(name)


def save_parquet(table, path):
    """Save a DataFrame as Parquet using DuckDB (so no extra Parquet library is needed)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect() as connection:
        connection.register("table_to_save", table)
        connection.execute(f"COPY table_to_save TO '{path.as_posix()}' (FORMAT PARQUET)")


def load_parquet(path):
    """Read a Parquet file into a DataFrame, with a helpful error if it is missing."""
    if not path.exists():
        raise FileNotFoundError(f"{path} not found. Run 'python run_pipeline.py' first.")
    with duckdb.connect() as connection:
        return connection.execute(f"SELECT * FROM read_parquet('{path.as_posix()}')").df()


def save_table(table, name):
    """Save a small result table as CSV in reports/tables."""
    config.TABLES_DIR.mkdir(parents=True, exist_ok=True)
    table.to_csv(config.TABLES_DIR / f"{name}.csv", index=False)


def _to_plain_python(value):
    """Convert NumPy and pandas values to types that JSON understands."""
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, pd.Timestamp):
        return str(value.date())
    raise TypeError(f"Cannot save {type(value)} as JSON")


def save_metrics(metrics, name):
    """Save a dictionary of results as JSON in reports/metrics."""
    config.METRICS_DIR.mkdir(parents=True, exist_ok=True)
    path = config.METRICS_DIR / f"{name}.json"
    path.write_text(json.dumps(metrics, indent=2, default=_to_plain_python), encoding="utf-8")


def load_metrics(name):
    """Read one of the JSON result files."""
    return json.loads((config.METRICS_DIR / f"{name}.json").read_text(encoding="utf-8"))
