"""Stage 4 - build the DuckDB warehouse by running the files in the sql folder."""
import re

import duckdb

from src import config
from src.utils import get_logger, save_table

log = get_logger("sql")

TABLE_SCRIPTS = ["01_core_tables.sql", "02_monthly_revenue.sql",
                 "03_cohort_retention.sql", "04_rfm_segments.sql"]


def fill_parameters(sql_text):
    """Replace $snapshot_date and $churn_days with the values from config.py."""
    return (sql_text.replace("$snapshot_date", f"'{config.SNAPSHOT_DATE.date()}'")
                    .replace("$churn_days", str(config.CHURN_DAYS)))


def split_named_queries(sql_text):
    """Split a file into {query name: query text} using the '-- name:' lines."""
    parts = re.split(r"^-- name:\s*(\w+)\s*$", sql_text, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2]))


def query(sql_text):
    """Run one query on the finished warehouse and return a DataFrame."""
    with duckdb.connect(str(config.WAREHOUSE_PATH), read_only=True) as connection:
        return connection.execute(sql_text).df()


def run():
    """Create all SQL tables, then run and save the interview queries."""
    config.WAREHOUSE_PATH.unlink(missing_ok=True)  # always build from zero, so reruns are identical
    with duckdb.connect(str(config.WAREHOUSE_PATH)) as connection:
        # Parallel sums can differ in the 15th decimal between runs. One thread is fast enough here.
        connection.execute("SET threads TO 1")
        for name in ["sales", "refunds"]:
            path = (config.PROCESSED_DIR / f"{name}.parquet").as_posix()
            connection.execute(f"CREATE TABLE {name} AS SELECT * FROM read_parquet('{path}')")
        for script in TABLE_SCRIPTS:
            connection.execute(fill_parameters((config.SQL_DIR / script).read_text(encoding="utf-8")))
        interview_sql = (config.SQL_DIR / "05_interview_queries.sql").read_text(encoding="utf-8")
        named_queries = split_named_queries(fill_parameters(interview_sql))
        for name, sql_text in named_queries.items():
            save_table(connection.execute(sql_text).df(), f"sql_{name}")
    log.info("Built warehouse and saved %d query results", len(named_queries))
