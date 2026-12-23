"""Stage 1 - download the official UCI file and convert the slow Excel file to Parquet."""
import hashlib
import io
import urllib.request
import zipfile
from concurrent.futures import ProcessPoolExecutor

import pandas as pd

from src import config
from src.utils import get_logger, save_parquet

log = get_logger("ingestion")

COLUMN_NAMES = {
    "Invoice": "invoice_no", "StockCode": "stock_code", "Description": "description",
    "Quantity": "quantity", "InvoiceDate": "invoice_ts", "Price": "unit_price",
    "Customer ID": "customer_id", "Country": "country",
}


def download_raw_file():
    """Download the ZIP from UCI unless we already have it, then check its fingerprint."""
    if not config.RAW_ZIP_PATH.exists():
        config.RAW_DIR.mkdir(parents=True, exist_ok=True)
        log.info("Downloading %s", config.DATASET_URL)
        try:
            urllib.request.urlretrieve(config.DATASET_URL, config.RAW_ZIP_PATH)
        except OSError as error:
            raise RuntimeError(
                "Download failed. Download the file by hand from "
                "https://archive.ics.uci.edu/dataset/502/online+retail+ii and save it as "
                f"{config.RAW_ZIP_PATH}") from error
    fingerprint = hashlib.sha256(config.RAW_ZIP_PATH.read_bytes()).hexdigest()
    if fingerprint != config.RAW_ZIP_SHA256:
        log.warning("The raw file differs from the version analysed here; results may change.")


def read_one_sheet(sheet_name):
    """Read one Excel sheet. Invoice and stock codes stay text because some contain letters."""
    with zipfile.ZipFile(config.RAW_ZIP_PATH) as archive:
        excel_name = next(name for name in archive.namelist() if name.endswith(".xlsx"))
        excel_bytes = io.BytesIO(archive.read(excel_name))
    sheet = pd.read_excel(excel_bytes, sheet_name=sheet_name,
                          dtype={"Invoice": str, "StockCode": str, "Description": str})
    sheet = sheet.rename(columns=COLUMN_NAMES)
    sheet["source_sheet"] = sheet_name
    return sheet


def run():
    """Create data/interim/raw_transactions.parquet (skipped when it already exists)."""
    output_path = config.INTERIM_DIR / "raw_transactions.parquet"
    if output_path.exists():
        log.info("Using cached %s", output_path.name)
        return
    download_raw_file()
    log.info("Reading 2 Excel sheets in parallel (about 1.5 minutes, only the first time)")
    with ProcessPoolExecutor(max_workers=2) as pool:
        sheets = list(pool.map(read_one_sheet, config.RAW_SHEETS))
    raw = pd.concat(sheets, ignore_index=True)
    save_parquet(raw, output_path)
    log.info("Saved %s raw rows", f"{len(raw):,}")
