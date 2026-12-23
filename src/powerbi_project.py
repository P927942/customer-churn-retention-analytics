"""Stage 12 - write a Power BI Project (PBIP): data model, DAX measures and six report pages as text.

A .pbix file can only be created by Power BI Desktop. A PBIP folder contains the same information
as text files. Open powerbi/ChurnRetention.pbip in Power BI Desktop, press Refresh, then
File > Save as > .pbix.
"""
import json
import shutil

import pandas as pd

from src import config
from src.utils import get_logger

log = get_logger("powerbi_project")
NAME = "ChurnRetention"
# Neutral default, the same for everybody. Users change it in Power BI: Transform data > Edit parameters.
# Power BI has no relative paths, so a parameter is the portable solution.
DEFAULT_DATA_FOLDER = "C:\\ChurnRetention\\powerbi\\data"
BASE_THEME = "CY24SU10"  # Microsoft theme that ships with Power BI Desktop; our colours go on top of it
SCHEMA = "https://developer.microsoft.com/json-schemas/fabric"

# (measure name, DAX, number format). All measures live in dim_customer except where noted.
MEASURES = {
    "dim_customer": [
        ("Total Customers", "COUNTROWS(dim_customer)", "#,0"),
        ("Active Customers", "CALCULATE([Total Customers], dim_customer[is_lapsed] = 0)", "#,0"),
        ("Lapsed Customers", "CALCULATE([Total Customers], dim_customer[is_lapsed] = 1)", "#,0"),
        ("Lapse Rate", "DIVIDE([Lapsed Customers] + 0, [Total Customers])", "0.0%"),
        ("Net Revenue", "SUM(dim_customer[net_revenue])", "£#,0"),
        ("Net Revenue Share", "DIVIDE([Net Revenue], CALCULATE([Net Revenue], ALLSELECTED(dim_customer)))", "0.0%"),
        ("Expected Revenue 12M", "SUM(dim_customer[expected_revenue_12m])", "£#,0"),
        ("CLV 12M Margin", "SUM(dim_customer[clv_12m_margin])", "£#,0"),
        ("Average CLV", "AVERAGE(dim_customer[clv_12m_margin])", "£#,0"),
        ("Average 90-Day Lapse Risk", "AVERAGE(dim_customer[churn_probability])", "0.0%"),
        ("Revenue at Risk", "SUM(dim_customer[revenue_at_risk])", "£#,0"),
        ("Revenue at Risk %",
         "DIVIDE([Revenue at Risk], CALCULATE([Expected Revenue 12M], dim_customer[is_lapsed] = 0))", "0.0%"),
        ("Projected Revenue Saved (Simulated)", "SUM(dim_customer[expected_revenue_saved])", "£#,0"),
        ("Planned Campaign Cost (Simulated)", "SUM(dim_customer[campaign_cost])", "£#,0"),
        ("Projected Net Benefit (Simulated)", "SUM(dim_customer[net_benefit])", "£#,0"),
        ("Projected ROI (Simulated)", "DIVIDE([Projected Net Benefit (Simulated)], [Planned Campaign Cost (Simulated)])", '0.00"x"'),
    ],
    "fact_orders": [
        ("Order Revenue", "SUM(fact_orders[revenue])", "£#,0"),
        ("Orders", "COUNTROWS(fact_orders)", "#,0"),
        ("Average Order Value", "DIVIDE([Order Revenue], [Orders])", "£#,0"),
        ("Buying Customers", "DISTINCTCOUNT(fact_orders[customer_id])", "#,0"),
        # HASONEVALUE keeps a measure blank when a total would have no meaning (e.g. adding rival strategies).
        ("Revenue Previous Month", "IF(HASONEVALUE(dim_date[month_name]), "
         "CALCULATE([Order Revenue], DATEADD(dim_date[date], -1, MONTH)))", "£#,0"),
        ("Revenue Growth %",
         "DIVIDE([Order Revenue] - [Revenue Previous Month], [Revenue Previous Month])", "0.0%"),
    ],
    "fact_cohort": [
        ("Retention Rate", "DIVIDE(CALCULATE(SUM(fact_cohort[active_customers]), fact_cohort[is_partial_month] = 0), "
         "CALCULATE(SUM(fact_cohort[cohort_size]), fact_cohort[is_partial_month] = 0))", "0.0%"),
        ("Comparable Retention", "DIVIDE(CALCULATE(SUM(fact_cohort[active_customers]), fact_cohort[is_comparable] = 1), "
         "CALCULATE(SUM(fact_cohort[cohort_size]), fact_cohort[is_comparable] = 1))", "0.0%"),
        ("Month 1 Retention", "CALCULATE([Comparable Retention], fact_cohort[month_number] = 1)", "0.0%"),
        ("Month 12 Retention", "CALCULATE([Comparable Retention], fact_cohort[month_number] = 12)", "0.0%"),
    ],
    "fact_survival": [("Survival Probability", "IF(HASONEVALUE(fact_survival[day]), "
                       "AVERAGE(fact_survival[survival_probability]))", "0.0%")],
    "fact_recommendation": [("Recommendation Net Benefit (Simulated)", "SUM(fact_recommendation[net_benefit])", "£#,0")],
    "fact_strategy": [("Strategy Net Benefit (Simulated)", "IF(HASONEVALUE(fact_strategy[strategy]), "
                       "SUM(fact_strategy[net_benefit]))", "£#,0")],
}
SORT_COLUMNS = {"month_name": "month_sort", "risk_band": "risk_band_sort", "value_band": "value_band_sort"}
COLUMN_FORMATS = {"campaign_cost": "£#,0", "net_benefit": "£#,0", "roi": '0.0"x"'}
LARGE_AMOUNTS = ["Net Revenue", "Expected Revenue 12M", "Revenue at Risk", "CLV 12M Margin",
                 "Projected Revenue Saved (Simulated)", "Projected Net Benefit (Simulated)"]
RELATIONSHIPS = [("fact_orders", "customer_id", "dim_customer", "customer_id"),
                 ("fact_orders", "order_date", "dim_date", "date")]


# ------------------------------------------------------------------ data model (TMDL files)
def column_type(series):
    """Return (Power BI data type, Power Query type) for a CSV column."""
    if series.name in {"date", "order_date", "cohort_month", "first_order_date", "last_order_date"}:
        return "dateTime", "type date"
    if pd.api.types.is_integer_dtype(series):
        return "int64", "Int64.Type"
    if pd.api.types.is_float_dtype(series):
        return "double", "type number"
    return "string", "type text"


def write_table_tmdl(table_name, folder):
    """Describe one table: measures, columns and the Power Query code that loads its CSV."""
    sample = pd.read_csv(config.POWERBI_DIR / "data" / f"{table_name}.csv")
    lines = [f"table {table_name}"]
    if table_name == "dim_date":
        lines.append("\tdataCategory: Time")
    for name, dax, number_format in MEASURES.get(table_name, []):
        lines += ["", f"\tmeasure '{name}' = {dax}", f"\t\tformatString: {number_format}"]
    types = []
    for column in sample.columns:
        model_type, query_type = column_type(sample[column])
        types.append(f'{{"{column}", {query_type}}}')
        lines += ["", f"\tcolumn {column}", f"\t\tdataType: {model_type}"]
        if column == "date":
            lines.append("\t\tisKey")
        if model_type == "dateTime":
            lines.append("\t\tformatString: yyyy-mm-dd")
        if column in COLUMN_FORMATS:
            lines.append(f"\t\tformatString: {COLUMN_FORMATS[column]}")
        lines += ["\t\tsummarizeBy: none", f"\t\tsourceColumn: {column}"]
        if SORT_COLUMNS.get(column) in sample.columns:  # only when this table has the sort column
            lines.append(f"\t\tsortByColumn: {SORT_COLUMNS[column]}")
    if table_name == "dim_date":
        lines += ["", "\thierarchy Calendar"]
        for level, column in [("Year", "year"), ("Quarter", "quarter"), ("Month", "month_name")]:
            lines += ["", f"\t\tlevel {level}", f"\t\t\tcolumn: {column}"]
    source = f'File.Contents(Text.TrimEnd(DataFolder, "\\") & "\\{table_name}.csv")'
    lines += ["", f"\tpartition {table_name} = m", "\t\tmode: import", "\t\tsource =", "\t\t\t\tlet",
              f'\t\t\t\t    Source = Csv.Document({source}, [Delimiter=",", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),',
              "\t\t\t\t    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),",
              '\t\t\t\t    EmptyToNull = Table.ReplaceValue(Headers, "", null, Replacer.ReplaceValue, Table.ColumnNames(Headers)),',
              f'\t\t\t\t    Typed = Table.TransformColumnTypes(EmptyToNull, {{{", ".join(types)}}}, "en-US")',
              "\t\t\t\tin", "\t\t\t\t    Typed", ""]
    (folder / "tables").mkdir(parents=True, exist_ok=True)
    (folder / "tables" / f"{table_name}.tmdl").write_text("\n".join(lines), encoding="utf-8")


def write_semantic_model(folder):
    """Write all model files."""
    definition = folder / "definition"
    definition.mkdir(parents=True)
    write_json(folder / "definition.pbism", {"version": "4.0", "settings": {}})
    (definition / "database.tmdl").write_text("database\n\tcompatibilityLevel: 1567\n", encoding="utf-8")
    table_names = sorted(path.stem for path in (config.POWERBI_DIR / "data").glob("*.csv"))
    references = "\n".join(f"ref table {name}" for name in table_names)
    (definition / "model.tmdl").write_text(
        "model Model\n\tculture: en-US\n\tdefaultPowerBIDataSourceVersion: powerBI_V3\n"
        f"\tsourceQueryCulture: en-US\n\n{references}\n", encoding="utf-8")
    (definition / "expressions.tmdl").write_text(
        f'expression DataFolder = "{DEFAULT_DATA_FOLDER}" meta [IsParameterQuery=true, Type="Text", '
        "IsParameterQueryRequired=true]\n", encoding="utf-8")
    (definition / "relationships.tmdl").write_text("\n".join(
        f"relationship {a}_{b}\n\tfromColumn: {a}.{b}\n\ttoColumn: {c}.{d}\n" for a, b, c, d in RELATIONSHIPS),
        encoding="utf-8")
    for table_name in table_names:
        write_table_tmdl(table_name, definition)


# ------------------------------------------------------------------ report pages (PBIR files)
def write_json(path, content):
    """Save a dictionary as a JSON file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content, indent=2), encoding="utf-8")


def text_value(text):
    """Wrap text the way Power BI stores constant values."""
    return {"expr": {"Literal": {"Value": "'" + text.replace("'", "''") + "'"}}}


def field(reference):
    """Turn 'table.column' or 'table.[Measure]' into a Power BI field reference."""
    table, name = reference.split(".", 1)
    kind, name = ("Measure", name[1:-1]) if name.startswith("[") else ("Column", name)
    return {"field": {kind: {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}},
            "queryRef": f"{table}.{name}", "nativeQueryRef": name}


def visual(kind, title, box, roles, **extra):
    """Describe one visual. box = (x, y, width, height). roles = {role: [field references]}."""
    state = {}
    for role, references in roles.items():
        projections = [field(reference) for reference in references]
        if role == "Category":
            projections[0]["active"] = True  # further fields become drill-down levels
        state[role] = {"projections": projections}
    x, y, width, height = box
    content = {"visualType": kind, "query": {"queryState": state}, "drillFilterOtherVisuals": True,
               "visualContainerObjects": {"title": [{"properties": {
                   "show": {"expr": {"Literal": {"Value": "true"}}}, "text": text_value(title)}}]}}
    if kind == "clusteredBarChart":  # longest bar on top
        content["query"]["sortDefinition"] = {"sort": [{"field": field(roles["Y"][0])["field"],
                                                        "direction": "Descending"}]}
    content.update(extra)
    return {"position": {"x": x, "y": y, "z": 0, "width": width, "height": height}, "visual": content}


def cards(references):
    """A row of equally wide KPI cards at the top of a page."""
    width = (1240 - 10 * (len(references) - 1)) / len(references)
    result = []
    for index, reference in enumerate(references):
        name = reference.split("[")[1][:-1]
        # The title already shows the name, so we hide the second label. Big amounts get one decimal (1.4M, not 1M).
        style = {"categoryLabels": [{"properties": {"show": {"expr": {"Literal": {"Value": "false"}}}}}]}
        # Other cards show the full number ("1D" means display units: none).
        label = {"labelPrecision": "1L"} if name in LARGE_AMOUNTS else {"labelDisplayUnits": "1D"}
        label["fontSize"] = "28D"  # a bigger font was cut off when the title needs two lines
        style["labels"] = [{"properties": {key: {"expr": {"Literal": {"Value": value}}} for key, value in label.items()}}]
        result.append(visual("card", name, (20 + index * (width + 10), 88, width, 108),
                             {"Values": [reference]}, objects=style))
    return result


def slicers():
    """The same three filters on every page except Cohort Retention."""
    fields = [("Market", "dim_customer.market"), ("Country", "dim_customer.country"),
              ("RFM segment", "dim_customer.rfm_segment")]
    dropdown = {"data": [{"properties": {"mode": text_value("Dropdown")}}],
                "header": [{"properties": {"show": {"expr": {"Literal": {"Value": "false"}}}}}]}
    return [visual("slicer", title, (20 + index * 250, 10, 240, 70), {"Values": [reference]}, objects=dropdown)
            for index, (title, reference) in enumerate(fields)]


def heatmap_colours(measure_reference):
    """Colour matrix cells from light to dark blue."""
    measure = field(measure_reference)
    gradient = {"linearGradient2": {"min": {"color": {"Literal": {"Value": "'#eef5fe'"}}},
                                    "max": {"color": {"Literal": {"Value": "'#257de0'"}}}}}
    return {"values": [{"properties": {"backColor": {"solid": {"color": {"expr": {"FillRule": {
        "Input": measure["field"], "FillRule": gradient}}}}}},
        "selector": {"data": [{"dataViewWildcard": {"matchingOption": 1}}], "metadata": measure["queryRef"]}}]}


def build_pages():
    """Return {page title: list of visuals} for the six pages."""
    left, right, wide = (20, 200, 615, 500), (645, 200, 615, 500), (20, 200, 1240, 500)
    customer, order, cohort = "dim_customer.", "fact_orders.", "fact_cohort."
    calendar = ["dim_date.year", "dim_date.quarter", "dim_date.month_name"]
    return {
        "Executive Overview": cards([customer + "[Total Customers]", customer + "[Net Revenue]",
                                     customer + "[Lapse Rate]", customer + "[Expected Revenue 12M]",
                                     customer + "[Revenue at Risk]"]) + [
            visual("clusteredColumnChart", "Revenue over time (drill: year, quarter, month)", left,
                   {"Category": calendar, "Y": [order + "[Order Revenue]"]}),
            visual("clusteredBarChart", "Net revenue by market and country (drill)", right,
                   {"Category": [customer + "market", customer + "country"], "Y": [customer + "[Net Revenue]"]})],
        "Churn (90-Day Lapse)": cards([customer + "[Active Customers]", customer + "[Lapsed Customers]",
                                 customer + "[Lapse Rate]", customer + "[Average 90-Day Lapse Risk]"]) + [
            visual("clusteredBarChart", "Lapse rate by segment", left,
                   {"Category": [customer + "rfm_segment"], "Y": [customer + "[Lapse Rate]"]}),
            visual("lineChart", "Survival: share of new customers not yet lapsed (all customers, not filtered)", right,
                   {"Category": ["fact_survival.day"], "Y": ["fact_survival.[Survival Probability]"]})],
        "Cohort Retention": cards([cohort + "[Month 1 Retention]", cohort + "[Month 12 Retention]"]) + [
            visual("pivotTable", "Retention by acquisition cohort and month", wide,
                   {"Rows": [cohort + "cohort_label"], "Columns": [cohort + "month_number"],
                    "Values": [cohort + "[Retention Rate]"]}, objects=heatmap_colours(cohort + "[Retention Rate]"))],
        "Customer Lifetime Value": cards([customer + "[Expected Revenue 12M]", customer + "[CLV 12M Margin]",
                                          customer + "[Average CLV]", order + "[Average Order Value]"]) + [
            visual("clusteredBarChart", "Average 12-month CLV by segment", left,
                   {"Category": [customer + "rfm_segment"], "Y": [customer + "[Average CLV]"]}),
            visual("tableEx", "Past revenue and expected future value by customer", right,
                   {"Values": [customer + "customer_id", customer + "rfm_segment", customer + "[Net Revenue]",
                               customer + "[Expected Revenue 12M]", customer + "[CLV 12M Margin]"]})],
        "Customer Segmentation": cards([customer + "[Total Customers]", customer + "[Net Revenue]",
                                        order + "[Orders]"]) + [
            visual("clusteredBarChart", "Customers by segment", left,
                   {"Category": [customer + "rfm_segment"], "Y": [customer + "[Total Customers]"]}),
            visual("tableEx", "Segment profile", right,
                   {"Values": [customer + "rfm_segment", customer + "[Total Customers]", customer + "[Net Revenue]",
                               customer + "[Net Revenue Share]", customer + "[Lapse Rate]"]})],
        "Revenue at Risk": cards([customer + "[Revenue at Risk]", customer + "[Projected Revenue Saved (Simulated)]",
                                  customer + "[Planned Campaign Cost (Simulated)]", customer + "[Projected Net Benefit (Simulated)]",
                                  customer + "[Projected ROI (Simulated)]"]) + [
            visual("pivotTable", "Revenue at risk: lapse risk x customer value", (20, 200, 480, 200),
                   {"Rows": [customer + "risk_band"], "Columns": [customer + "value_band"],
                    "Values": [customer + "[Revenue at Risk]"]}, objects=heatmap_colours(customer + "[Revenue at Risk]")),
            visual("clusteredBarChart", "Net benefit by strategy (simulated, not filtered)", (20, 410, 480, 290),
                   {"Category": ["fact_strategy.strategy"], "Y": ["fact_strategy.[Strategy Net Benefit (Simulated)]"]}),
            visual("tableEx", "Ranked actions (simulated, not filtered)", (510, 200, 750, 500),
                   {"Values": ["fact_recommendation." + name for name in
                               ["rank", "segment", "intervention", "customers", "campaign_cost", "net_benefit", "roi"]]})],
    }


def write_report(folder):
    """Write the report settings, theme and pages."""
    theme_name = "ChurnTheme.json"
    theme = {"name": "Churn Retention", "dataColors": ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac",
                                                       "#008a17", "#6a4ce2", "#ec4647"],
             "background": "#FFFFFF", "foreground": "#191919", "tableAccent": "#257de0"}
    write_json(folder / "definition.pbir", {
        "$schema": f"{SCHEMA}/item/report/definitionProperties/1.0.0/schema.json", "version": "4.0",
        "datasetReference": {"byPath": {"path": f"../{NAME}.SemanticModel"}}})
    write_json(folder / "StaticResources" / "RegisteredResources" / theme_name, theme)
    write_json(config.POWERBI_DIR / "theme.json", theme)
    definition = folder / "definition"
    write_json(definition / "version.json", {
        "$schema": f"{SCHEMA}/item/report/definition/versionMetadata/1.0.0/schema.json", "version": "2.0.0"})
    write_json(definition / "report.json", {
        "$schema": f"{SCHEMA}/item/report/definition/report/1.0.0/schema.json", "layoutOptimization": "None",
        "themeCollection": {"baseTheme": {"name": BASE_THEME, "reportVersionAtImport": "5.61",
                                          "type": "SharedResources"},
                            "customTheme": {"name": theme_name, "reportVersionAtImport": "5.61",
                                            "type": "RegisteredResources"}},
        "resourcePackages": [{"name": "SharedResources", "type": "SharedResources",
                              "items": [{"name": BASE_THEME, "path": f"BaseThemes/{BASE_THEME}.json",
                                         "type": "BaseTheme"}]},
                             {"name": "RegisteredResources", "type": "RegisteredResources",
                              "items": [{"name": theme_name, "path": theme_name, "type": "CustomTheme"}]}]})
    page_ids = []
    for number, (title, visuals) in enumerate(build_pages().items(), start=1):
        page_id = f"page{number}"
        page_ids.append(page_id)
        write_json(definition / "pages" / page_id / "page.json", {
            "$schema": f"{SCHEMA}/item/report/definition/page/1.0.0/schema.json", "name": page_id,
            "displayName": title, "displayOption": "FitToPage", "height": 720, "width": 1280})
        # Cohort numbers are already summed per month, so customer filters cannot change them: no slicers there.
        filters = [] if title == "Cohort Retention" else slicers()
        for index, content in enumerate(filters + visuals, start=1):
            visual_id = f"p{number}visual{index}"
            content["position"].update(z=index * 1000, tabOrder=index * 1000)
            write_json(definition / "pages" / page_id / "visuals" / visual_id / "visual.json", {
                "$schema": f"{SCHEMA}/item/report/definition/visualContainer/1.0.0/schema.json",
                "name": visual_id, **content})
    write_json(definition / "pages" / "pages.json", {
        "$schema": f"{SCHEMA}/item/report/definition/pagesMetadata/1.0.0/schema.json",
        "pageOrder": page_ids, "activePageName": page_ids[0]})


def write_measure_list():
    """Save all DAX measures in one readable file for the build guide and interviews."""
    lines = ["-- All DAX measures (generated by src/powerbi_project.py)"]
    for table, measures in MEASURES.items():
        lines += ["", f"-- Table: {table}"] + [f"{name} = {dax}" for name, dax, _ in measures]
    (config.POWERBI_DIR / "measures.dax").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run():
    """Recreate the PBIP folder from zero."""
    model_folder = config.POWERBI_DIR / f"{NAME}.SemanticModel"
    report_folder = config.POWERBI_DIR / f"{NAME}.Report"
    for folder in [model_folder, report_folder]:  # both folders contain generated files only
        if folder.exists():
            shutil.rmtree(folder)
    write_semantic_model(model_folder)
    write_report(report_folder)
    write_json(config.POWERBI_DIR / f"{NAME}.pbip", {
        "$schema": f"{SCHEMA}/pbip/pbipProperties/1.0.0/schema.json", "version": "1.0",
        "artifacts": [{"report": {"path": f"{NAME}.Report"}}], "settings": {"enableAutoRecovery": True}})
    write_measure_list()
    log.info("Wrote PBIP project with %d measures and 6 pages", sum(len(group) for group in MEASURES.values()))
