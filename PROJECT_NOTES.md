# Project notes

## Status
Complete, audited and tested in Power BI Desktop. See `PROGRESS.md`.

## Architecture
`run_pipeline.py` calls `run()` in each `src/` module. Stages pass data through files, so any stage can be rerun alone.

raw Excel > `data/interim` Parquet > cleaned Parquet > DuckDB warehouse > analysis modules > `reports/` > `powerbi/` and `dashboard/`

## Key decisions
| Decision | Reason |
|---|---|
| UCI Online Retail II | Real dates, revenue and a clear licence |
| Lapse = more than 90 days silent | 80.5% of repeat gaps are 90 days or shorter |
| Count shopping days, not invoices | Two invoices on one day are one buying decision |
| Exclude the December 2009 cohort | True start dates are unknown |
| Own BG/NBD code | `lifetimes` is no longer maintained; our code matches it |
| CLV calibration by group | Raw December forecast was 35% too high in the backtest |
| Logistic regression | Tied with gradient boosting, easier to explain |
| Seasonal shift on risk | Lapse rate is 31% in autumn and 61% in winter. The shift and threshold come from out-of-fold predictions only |
| Remove only proven sheet copies | Every removed line has an identical twin in the other sheet |
| Power BI `DataFolder` parameter | Power BI has no relative paths; the default is neutral |
| Value formula with `value_if_kept` | CLV already contains churn; a simple product would count it twice |
| Greedy budget optimizer | Within 0.001% of the upper limit and easy to explain |

## Environment
* Virtual environment: `~/.venvs/customer-churn` (outside OneDrive on purpose).
* Windows Application Control blocks pyarrow, python-calamine and scikit-learn 1.10. Do not add them. Use DuckDB for Parquet.
* `reports/tables`, `reports/metrics`, `powerbi/` (except the guide) and `dashboard/dashboard.html` are generated. Edit the code, not these files.
* `powerbi/ChurnRetention.pbix` is saved by hand in Desktop. After a change in the data, refresh and save it again.
* Power BI Desktop needs a base theme in `report.json` and version 2.0.0 in `version.json`. Without them it shows no pages, although the files are valid.

## If you change something
Edit `src/config.py`, run `python run_pipeline.py --from-stage <stage>`, then `python -m pytest`. The numbers in the Markdown files are typed by hand and must be updated.
