"""Every setting of the project lives here, so nothing is hidden inside the code.

Settings are split into three groups:
  1. PATHS                - where files live (relative to this file, so it runs on any computer)
  2. ANALYTICAL CHOICES   - definitions we chose after looking at the data
  3. BUSINESS ASSUMPTIONS - numbers that are NOT in the data. They are simulated and labelled so.
"""
from pathlib import Path

import pandas as pd

# ---------------------------------------------------------------- 1. PATHS
PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"
INTERIM_DIR = PROJECT_ROOT / "data" / "interim"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
SQL_DIR = PROJECT_ROOT / "sql"
FIGURES_DIR = PROJECT_ROOT / "reports" / "figures"
TABLES_DIR = PROJECT_ROOT / "reports" / "tables"
METRICS_DIR = PROJECT_ROOT / "reports" / "metrics"
POWERBI_DIR = PROJECT_ROOT / "powerbi"
WAREHOUSE_PATH = PROCESSED_DIR / "warehouse.duckdb"

DATASET_URL = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"
RAW_ZIP_PATH = RAW_DIR / "online_retail_ii.zip"
# Fingerprint of the file we analysed. A different value means the source changed.
RAW_ZIP_SHA256 = "572e36277c2390fbfde10664750731e0a86f55e33470d91919085f0408e67bfb"
RAW_SHEETS = ["Year 2009-2010", "Year 2010-2011"]

# ---------------------------------------------------------------- 2. ANALYTICAL CHOICES
DATA_START = pd.Timestamp("2009-12-01")
SNAPSHOT_DATE = pd.Timestamp("2011-12-09")      # last day in the data = "today"
SECOND_SHEET_START = pd.Timestamp("2010-12-01")  # both sheets contain 1-9 Dec 2010

# A customer is "lapsed" (operational churn) after this many days without an order.
# About 80% of all gaps between repeat orders are 88 days or shorter.
CHURN_DAYS = 90
CHURN_DAYS_SENSITIVITY = [60, 90, 120, 180]

# Customers first seen in December 2009 were probably customers before the file starts,
# so their true start date is unknown (left truncation).
LEFT_TRUNCATED_COHORT = "2009-12"
PARTIAL_MONTH = "2011-12"                        # the data stops on 9 December

# Churn model: features use data up to the cutoff; the label looks at the next 90 days.
TRAIN_CUTOFFS = [pd.Timestamp(d) for d in
                 ["2010-06-12", "2010-09-10", "2010-12-09", "2011-03-11", "2011-06-12"]]
TEST_CUTOFF = pd.Timestamp("2011-09-10")         # its label window ends exactly at the snapshot

CLV_HORIZON_MONTHS = 12
CLV_CALIBRATION_END = pd.Timestamp("2011-06-12")  # 180-day holdout for CLV validation
# One year before the snapshot: lets us compare a full 12-month forecast with what really happened.
FULL_YEAR_BACKTEST_CUTOFF = pd.Timestamp("2010-12-09")
RANDOM_SEED = 42

# ---------------------------------------------------------------- 3. BUSINESS ASSUMPTIONS (SIMULATED)
GROSS_MARGIN = 0.35            # the data has no costs; assumed share of revenue kept as margin
GROSS_MARGIN_RANGE = (0.25, 0.35, 0.45)
ANNUAL_DISCOUNT_RATE = 0.10    # value of money next year compared with today
CAMPAIGN_BUDGET = 5_000.0      # GBP available for one retention campaign

# churn_reduction = RELATIVE cut in lapse probability (0.10 turns 50% into 45%).
# None of these effects was measured. An A/B test must replace them before real spending.
INTERVENTIONS = [
    # name, fixed cost per customer, voucher share of next order, flat cost if used, low/base/high effect
    {"intervention": "Reminder email", "fixed_cost": 0.25, "discount_rate": 0.00,
     "redeemed_cost": 0.0, "effect_low": 0.00, "effect_base": 0.02, "effect_high": 0.04},
    {"intervention": "Personalised product email", "fixed_cost": 1.00, "discount_rate": 0.00,
     "redeemed_cost": 0.0, "effect_low": 0.01, "effect_base": 0.04, "effect_high": 0.07},
    {"intervention": "Free shipping on next order", "fixed_cost": 1.00, "discount_rate": 0.00,
     "redeemed_cost": 10.0, "effect_low": 0.03, "effect_base": 0.08, "effect_high": 0.13},
    {"intervention": "10% voucher on next order", "fixed_cost": 1.00, "discount_rate": 0.10,
     "redeemed_cost": 0.0, "effect_low": 0.05, "effect_base": 0.11, "effect_high": 0.17},
    {"intervention": "Account manager call", "fixed_cost": 15.00, "discount_rate": 0.00,
     "redeemed_cost": 0.0, "effect_low": 0.05, "effect_base": 0.15, "effect_high": 0.25},
    {"intervention": "Account manager call + 10% voucher", "fixed_cost": 16.00, "discount_rate": 0.10,
     "redeemed_cost": 0.0, "effect_low": 0.09, "effect_base": 0.22, "effect_high": 0.35},
]
