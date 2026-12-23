"""Stage 2 - turn raw invoice lines into trustworthy sales, and record what every rule removed."""
import pandas as pd

from src import config
from src.utils import get_logger, load_parquet, save_parquet, save_table

log = get_logger("cleaning")

BUSINESS_COLUMNS = ["invoice_no", "stock_code", "description", "quantity",
                    "invoice_ts", "unit_price", "customer_id", "country"]


def find_repeated_records(raw):
    """Find first-sheet lines that have an identical twin in the second sheet.

    Both sheets cover 1-9 December 2010. We do not simply trust the dates: a line counts as
    repeated only if ALL eight columns are equal. If a line appears twice in one sheet, it
    needs two twins in the other sheet (occurrence_number takes care of this).
    Returns (row labels to remove, first-sheet lines without a twin, second-sheet lines without a twin).
    """
    first_sheet = raw[raw["source_sheet"] == config.RAW_SHEETS[0]]
    second_sheet = raw[raw["source_sheet"] == config.RAW_SHEETS[1]]
    first = first_sheet[first_sheet["invoice_ts"] >= config.SECOND_SHEET_START]
    second = second_sheet[second_sheet["invoice_ts"] <= first_sheet["invoice_ts"].max()]
    keys = BUSINESS_COLUMNS + ["occurrence_number"]

    def add_occurrence_number(lines):
        numbered = lines[BUSINESS_COLUMNS].copy()
        numbered["occurrence_number"] = lines.groupby(BUSINESS_COLUMNS, dropna=False).cumcount()
        return numbered.rename_axis("row_label").reset_index()

    pairs = add_occurrence_number(first).merge(add_occurrence_number(second), on=keys, how="outer",
                                               suffixes=("_first", "_second"), indicator=True)
    repeated = pairs.loc[pairs["_merge"] == "both", "row_label_first"].astype(int)
    return (list(repeated), int((pairs["_merge"] == "left_only").sum()),
            int((pairs["_merge"] == "right_only").sum()))


def remove_sheet_overlap(raw):
    """Drop only the first-sheet lines that are proven copies of second-sheet lines."""
    repeated, first_only, second_only = find_repeated_records(raw)
    if first_only or second_only:
        log.warning("Overlap: %d first-sheet and %d second-sheet lines have no twin; they are kept",
                    first_only, second_only)
    return raw.drop(index=repeated)


def summarise_duplicates(raw):
    """Measure how many lines and how much money the two duplicate rules affect."""
    repeated, first_only, second_only = find_repeated_records(raw)
    after_overlap = standardise_text(raw.drop(index=repeated))
    groups = [("Same record in both sheets", raw.loc[repeated], first_only + second_only),
              ("Same record twice in one sheet", after_overlap[after_overlap.duplicated(BUSINESS_COLUMNS)], None)]
    rows = []
    for name, lines, without_twin in groups:
        value = lines["quantity"] * lines["unit_price"]
        # Only identified customers and real products reach our analysis.
        relevant = lines["customer_id"].notna() & lines["stock_code"].str.match(r"^\d{5}") & (value > 0)
        rows.append({"duplicate_type": name, "lines": len(lines), "invoices": lines["invoice_no"].nunique(),
                     "lines_without_twin": without_twin, "sales_value_gbp": value[value > 0].sum(),
                     "cancelled_value_gbp": value[value < 0].sum(), "net_value_gbp": value.sum(),
                     "relevant_sales_lines": int(relevant.sum()), "relevant_sales_gbp": value[relevant].sum()})
    return pd.DataFrame(rows).round(2)


def standardise_text(lines):
    """Trim spaces and use capital letters so '85123a' and '85123A ' become the same product."""
    lines = lines.copy()
    lines["stock_code"] = lines["stock_code"].str.strip().str.upper()
    lines["description"] = lines["description"].str.strip().fillna("UNKNOWN")
    lines["invoice_no"] = lines["invoice_no"].str.strip().str.upper()
    lines["country"] = lines["country"].str.strip().replace({"EIRE": "Ireland"})
    return lines


def match_cancellations(lines):
    """Find purchases that were later cancelled in full.

    A cancellation is matched to the MOST RECENT earlier purchase with the same customer,
    product, quantity and price. Both lines are then removed, because the sale never really
    happened. Returns the set of row labels to remove.
    """
    lines = lines.assign(abs_quantity=lines["quantity"].abs())
    keys = ["customer_id", "stock_code", "abs_quantity", "unit_price"]
    # Only products that some customer cancelled need the slower row-by-row check.
    cancelled_keys = lines.loc[lines["quantity"] < 0, keys].drop_duplicates()
    candidates = (lines.reset_index(names="row_label")
                  .merge(cancelled_keys, on=keys)
                  # On equal timestamps, purchases (positive quantity) come first.
                  .sort_values(["invoice_ts", "quantity"], ascending=[True, False]))
    rows_to_remove = set()
    for _, group in candidates.groupby(keys, sort=False):
        open_purchases = []  # a stack: the last purchase added is the first one cancelled
        for row_label, quantity in zip(group["row_label"], group["quantity"]):
            if quantity > 0:
                open_purchases.append(row_label)
            elif open_purchases:
                rows_to_remove.update([open_purchases.pop(), row_label])
    return rows_to_remove


def match_manual_reversals(lines, max_days=7):
    """Find purchases reversed by a 'Manual' (code M) credit of exactly the same value.

    Staff sometimes corrected a wrong order with a manual credit instead of a normal
    cancellation (for example a 38,970 GBP typing mistake reversed 3 minutes later).
    We only accept a match within a few days, so unrelated equal amounts are not joined.
    """
    values = (lines["quantity"] * lines["unit_price"]).round(2)
    lines = lines.assign(line_value=values, row_label=lines.index)
    credits = lines[(lines["stock_code"] == "M") & (values < 0)].assign(line_value=lambda t: -t["line_value"])
    purchases = lines[lines["stock_code"].str.match(r"^\d{5}") & (values > 0)]
    pairs = credits.merge(purchases, on=["customer_id", "line_value"], suffixes=("_credit", "_sale"))
    delay = pairs["invoice_ts_credit"] - pairs["invoice_ts_sale"]
    pairs = pairs[(delay >= pd.Timedelta(0)) & (delay <= pd.Timedelta(days=max_days))]
    # Use the latest matching purchase, and use each purchase only once.
    pairs = (pairs.sort_values("invoice_ts_sale", ascending=False)
             .drop_duplicates("row_label_credit").drop_duplicates("row_label_sale"))
    return set(pairs["row_label_credit"]) | set(pairs["row_label_sale"])


def clean_transactions(raw):
    """Apply the cleaning rules in order. Returns (sales, refunds, cleaning_log)."""
    cleaning_log = []

    def record(step, before, after):
        """Remember how many rows and how much money each rule removed."""
        before_value = (before["quantity"] * before["unit_price"]).sum()
        after_value = (after["quantity"] * after["unit_price"]).sum()
        cleaning_log.append({"step": step, "rows_before": len(before), "rows_after": len(after),
                             "rows_removed": len(before) - len(after),
                             "net_value_removed_gbp": round(before_value - after_value, 2)})
        return after

    lines = record("Remove days repeated in both sheets", raw, remove_sheet_overlap(raw))
    lines = standardise_text(lines)
    lines = record("Remove exact duplicate lines", lines, lines.drop_duplicates(BUSINESS_COLUMNS))
    lines = record("Remove lines without customer ID", lines, lines[lines["customer_id"].notna()])
    lines = record("Remove purchases reversed by a manual credit (both lines)", lines,
                   lines.drop(index=list(match_manual_reversals(lines))))
    # Real products start with 5 digits. POST, M, D, ADJUST, TEST001... are not products.
    is_product = lines["stock_code"].str.match(r"^\d{5}")
    lines = record("Remove non-product codes", lines, lines[is_product])
    lines = record("Remove zero or negative prices", lines, lines[lines["unit_price"] > 0])
    lines["customer_id"] = lines["customer_id"].astype(int)
    lines = record("Remove purchases cancelled in full (both lines)", lines,
                   lines.drop(index=list(match_cancellations(lines))))

    lines = lines.assign(line_revenue=lines["quantity"] * lines["unit_price"],
                         order_date=lines["invoice_ts"].dt.normalize())
    keep = ["invoice_no", "stock_code", "description", "quantity", "unit_price", "line_revenue",
            "invoice_ts", "order_date", "customer_id", "country"]
    sales = record("Move partial refunds to their own table", lines, lines[lines["quantity"] > 0])
    refunds = lines.loc[lines["quantity"] < 0, keep]
    return sales[keep], refunds, pd.DataFrame(cleaning_log)


def run():
    """Read raw data, clean it and save the sales and refunds tables."""
    raw = load_parquet(config.INTERIM_DIR / "raw_transactions.parquet")
    sales, refunds, cleaning_log = clean_transactions(raw)
    save_parquet(sales, config.PROCESSED_DIR / "sales.parquet")
    save_parquet(refunds, config.PROCESSED_DIR / "refunds.parquet")
    save_table(cleaning_log, "cleaning_log")
    save_table(summarise_duplicates(raw), "duplicate_verification")
    log.info("Kept %s sales lines and %s refund lines", f"{len(sales):,}", f"{len(refunds):,}")
