"""Checks on the real pipeline results: different calculations must agree with each other."""
import json
import re
import sys

import numpy as np
import pandas as pd
import pytest

from src import config
from src.cohort_analysis import calculate_cohorts_in_pandas
from src.sql_layer import query
from src.utils import load_metrics, load_parquet

pytestmark = pytest.mark.usefixtures("pipeline_outputs")


def read_table(name):
    return pd.read_csv(config.TABLES_DIR / f"{name}.csv")


def test_cleaning_log_explains_every_row():
    log = read_table("cleaning_log")
    assert (log["rows_after"].iloc[:-1].to_numpy() == log["rows_before"].iloc[1:].to_numpy()).all()
    assert log["rows_after"].iloc[-1] == query("SELECT COUNT(*) AS n FROM sales")["n"][0]


def test_sql_customer_table_matches_pandas():
    sales, refunds = (load_parquet(config.PROCESSED_DIR / f"{name}.parquet") for name in ["sales", "refunds"])
    customers = query("SELECT * FROM customer_summary").set_index("customer_id").sort_index()
    grouped = sales.groupby("customer_id")
    assert np.allclose(customers["gross_revenue"], grouped["line_revenue"].sum())
    assert (customers["order_days"] == grouped["order_date"].nunique()).all()
    recency = (config.SNAPSHOT_DATE - grouped["order_date"].max()).dt.days
    assert (customers["is_lapsed"] == (recency > config.CHURN_DAYS)).all()
    in_scope = refunds[refunds["customer_id"].isin(customers.index)]
    assert customers["refunded_value"].sum() == pytest.approx(-in_scope["line_revenue"].sum())


def test_sql_cohorts_match_pandas():
    sql = query("SELECT * FROM cohort_retention")
    pandas_result = calculate_cohorts_in_pandas(query("SELECT * FROM order_days"))
    for row in sql.itertuples():
        expected = pandas_result.loc[pd.Period(row.cohort_month, "M"), row.month_number]
        assert row.retention_rate == pytest.approx(expected)


def test_monthly_revenue_adds_up():
    monthly = query("SELECT * FROM monthly_revenue")
    assert monthly["revenue"].sum() == pytest.approx(query("SELECT SUM(line_revenue) AS s FROM sales")["s"][0])
    assert np.allclose(monthly["revenue"], monthly["new_customer_revenue"] + monthly["returning_customer_revenue"])


def test_survival_curve_only_goes_down():
    curve = read_table("survival_curve")["survival_probability"]
    assert curve.iloc[0] == 1 and (curve.diff().dropna() <= 1e-12).all()


def test_churn_model_beats_baselines():
    results = read_table("churn_model_comparison")
    test = results[results["data"] == "test"].set_index("model")
    winner = load_metrics("churn_model")["selected_model"]
    for baseline in ["Constant rate (baseline)", "Recency only (baseline)"]:
        assert test.loc[winner, "roc_auc"] > test.loc[baseline, "roc_auc"]
        assert test.loc[winner, "brier"] < test.loc[baseline, "brier"]


def test_money_identities_in_final_table():
    table = read_table("retention_recommendations")
    assert np.allclose(table["margin_saved"], table["expected_revenue_saved"] * config.GROSS_MARGIN)
    assert np.allclose(table["net_benefit"], table["margin_saved"] - table["campaign_cost"])
    assert np.allclose(table["roi"], table["net_benefit"] / table["campaign_cost"])
    assert (table["expected_revenue_saved"] <= table["revenue_at_risk"]).all()
    assert table["campaign_cost"].sum() <= config.CAMPAIGN_BUDGET
    assert table["net_benefit"].is_monotonic_decreasing


def test_kept_and_lapsed_values_average_to_the_forecast():
    table = load_parquet(config.PROCESSED_DIR / "customer_risk_value.parquet")
    churn = table["churn_probability"]
    average = (1 - churn) * table["value_if_kept"] + churn * table["value_if_lapsed"]
    assert np.allclose(average, table["discounted_revenue_12m"])


def test_action_list_has_one_offer_per_active_customer():
    actions = read_table("retention_customer_action_list")
    active = query("SELECT customer_id FROM customer_summary WHERE is_lapsed = 0")["customer_id"]
    assert actions["customer_id"].is_unique and actions["customer_id"].isin(active).all()


def model_fields():
    """Read all columns and measures from the Power BI model files."""
    fields = set()
    for path in (config.POWERBI_DIR / "ChurnRetention.SemanticModel" / "definition" / "tables").glob("*.tmdl"):
        text = path.read_text(encoding="utf-8")
        fields |= {(path.stem, name) for name in re.findall(r"^\tcolumn (\w+)$", text, re.MULTILINE)}
        fields |= {(path.stem, name) for name in re.findall(r"^\tmeasure '(.+?)' =", text, re.MULTILINE)}
    return fields


def test_power_bi_visuals_use_existing_fields():
    fields, checked = model_fields(), 0
    for path in (config.POWERBI_DIR / "ChurnRetention.Report").rglob("visual.json"):
        state = json.loads(path.read_text(encoding="utf-8"))["visual"]["query"]["queryState"]
        for role in state.values():
            for projection in role["projections"]:
                assert tuple(projection["queryRef"].split(".", 1)) in fields, projection["queryRef"]
                checked += 1
    assert checked > 50


def test_dax_measures_use_existing_columns_and_measures():
    fields = model_fields()
    measure_names = {name for _, name in fields}
    for line in (config.POWERBI_DIR / "measures.dax").read_text(encoding="utf-8").splitlines():
        if " = " not in line or line.startswith("--"):
            continue
        dax = line.split(" = ", 1)[1]
        for table, column in re.findall(r"(\w+)\[(.+?)\]", dax):
            assert (table, column) in fields, line
        for name in re.findall(r"(?<!\w)\[(.+?)\]", dax):
            assert name in measure_names, line


def test_overlap_verification_found_a_twin_for_every_line():
    check = read_table("duplicate_verification").set_index("duplicate_type")
    log = read_table("cleaning_log")
    assert check.loc["Same record in both sheets", "lines_without_twin"] == 0
    assert check["lines"].tolist() == log["rows_removed"].iloc[:2].tolist()


def test_project_files_contain_no_personal_path():
    for folder, pattern in [("powerbi", "*"), ("src", "*.py"), ("sql", "*.sql"), ("notebooks", "*.ipynb"), ("docs", "*.md")]:
        for path in (config.PROJECT_ROOT / folder).rglob(pattern):
            if path.is_file() and path.suffix != ".pbix":
                text = path.read_text(encoding="utf-8", errors="ignore")
                assert not re.search(r"[A-Za-z]:[\\/]+Users[\\/]", text), path


def test_every_imported_package_is_in_requirements():
    names = {"sklearn": "scikit-learn"}
    required = {line.split("==")[0].strip() for line in
                (config.PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines() if line.strip()}
    imported = set()
    for folder in ["src", "tests"]:
        for path in (config.PROJECT_ROOT / folder).glob("*.py"):
            imported |= set(re.findall(r"^(?:from|import) (\w+)", path.read_text(encoding="utf-8"), re.MULTILINE))
    third_party = {names.get(name, name) for name in imported - set(sys.stdlib_module_names) - {"src"}}
    assert third_party <= required, third_party - required


def test_every_power_bi_measure_has_one_expected_value():
    expected = pd.read_csv(config.POWERBI_DIR / "expected_measure_values.csv")
    lines = (config.POWERBI_DIR / "measures.dax").read_text(encoding="utf-8").splitlines()
    names = [line.split(" = ")[0] for line in lines if " = " in line and not line.startswith("--")]
    assert len(names) == 29
    assert sorted(names) == sorted(expected["measure"])
    assert expected["expected_value"].notna().all()


def test_power_bi_report_has_the_parts_desktop_needs():
    # Without a base theme and format 2.0.0, Desktop opened the project with no pages (found on 23 Dec 2026).
    definition = config.POWERBI_DIR / "ChurnRetention.Report" / "definition"
    report = json.loads((definition / "report.json").read_text(encoding="utf-8"))
    assert "baseTheme" in report["themeCollection"]
    assert json.loads((definition / "version.json").read_text(encoding="utf-8"))["version"] == "2.0.0"
    assert len(json.loads((definition / "pages" / "pages.json").read_text(encoding="utf-8"))["pageOrder"]) == 6


def test_power_bi_sort_columns_exist_in_the_same_table():
    # Desktop refuses to open the whole project if one of these references is broken.
    for path in (config.POWERBI_DIR / "ChurnRetention.SemanticModel" / "definition" / "tables").glob("*.tmdl"):
        text = path.read_text(encoding="utf-8")
        columns = set(re.findall(r"^\tcolumn (\S+)", text, re.MULTILINE))
        assert set(re.findall(r"sortByColumn: (\S+)", text)) <= columns, path.name
