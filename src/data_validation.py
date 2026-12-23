"""Stage 3 - automatic data checks. The pipeline stops if a critical check fails."""
import pandas as pd

from src import config
from src.utils import get_logger, load_parquet, save_table

log = get_logger("validation")


def validate(sales, refunds):
    """Run each check and return a table with one row per check."""
    checks = [
        ("No missing values in key columns", int(sales[["invoice_no", "stock_code", "customer_id",
                                                        "order_date", "line_revenue"]].isna().sum().sum())),
        ("All quantities are positive", int((sales["quantity"] <= 0).sum())),
        ("All prices are positive", int((sales["unit_price"] <= 0).sum())),
        ("Line revenue = quantity x price",
         int(((sales["quantity"] * sales["unit_price"] - sales["line_revenue"]).abs() > 0.001).sum())),
        ("All dates are inside the data period",
         int((~sales["order_date"].between(config.DATA_START, config.SNAPSHOT_DATE)).sum())),
        ("No exact duplicate sales lines",
         int(sales.duplicated(["invoice_no", "stock_code", "description", "quantity", "invoice_ts",
                               "unit_price", "customer_id", "country"]).sum())),
        ("Every stock code is a product", int((~sales["stock_code"].str.match(r"^\d{5}")).sum())),
        ("Each invoice belongs to one customer",
         int((sales.groupby("invoice_no")["customer_id"].nunique() > 1).sum())),
        ("No cancellation invoices among sales", int(sales["invoice_no"].str.startswith("C").sum())),
        ("All refund lines are negative", int((refunds["line_revenue"] >= 0).sum())),
    ]
    report = pd.DataFrame(checks, columns=["check", "failing_rows"])
    report["status"] = report["failing_rows"].map(lambda count: "PASS" if count == 0 else "FAIL")
    return report


def run():
    """Validate the cleaned tables, save the report and stop if anything failed."""
    report = validate(load_parquet(config.PROCESSED_DIR / "sales.parquet"),
                      load_parquet(config.PROCESSED_DIR / "refunds.parquet"))
    save_table(report, "data_validation_report")
    failed = report[report["status"] == "FAIL"]
    if len(failed):
        raise ValueError(f"Data validation failed:\n{failed.to_string(index=False)}")
    log.info("All %d data checks passed", len(report))
