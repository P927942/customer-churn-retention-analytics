# Customer Churn & Retention Intelligence

**Which customers are going inactive, how much money is at risk, and where should a limited retention budget go?**

> **What "churn" means here:** no order for more than 90 days ("lapsed"). This is *inactivity*, not proof that a customer is lost. 54% of customers who reach 90 silent days order again within the next 180 days.

## Business problem

An online gift shop has customers who buy once and disappear. Nobody cancels a contract, so the company does not see who is leaving. The marketing team has a limited budget (£5,000 in this scenario) and cannot contact everybody.

Most churn projects stop at "this customer has a 70% churn risk". This one continues to a decision: which customer to contact, with which offer, at what cost, for what expected return.

Built with Python, SQL (DuckDB) and Power BI on 1,067,371 real transaction lines from a UK online gift wholesaler (UCI Online Retail II, December 2009 to December 2011).

## Dashboard

**Power BI: executive overview**

![Power BI executive overview](docs/images/powerbi_executive_overview.png)

**Browser version: revenue at risk and campaign plan (simulated)**

![Revenue at risk page](docs/images/dashboard_revenue_at_risk.png)

<details>
<summary>More pages: 90-day lapse and cohort retention</summary>

![90-day lapse page](docs/images/dashboard_lapse.png)

![Cohort retention page](docs/images/dashboard_cohort_retention.png)

</details>

## Main results

| Question | Answer |
|---|---|
| Who is inactive? | 50.7% of 5,839 customers have been silent for more than 90 days. The rate is 78% for one-time buyers and 11% for customers with 11+ orders. |
| When? | At the start. Only 42% of new customers place a second order within 90 days. Month-1 retention is 20.9%. |
| Which season is worst? | Winter. 61% of customers active in December 2010 bought nothing in the next 90 days, against 31-32% in the two autumn periods. |
| How much is at risk? | £1.42M of the £6.12M expected from active customers over 12 months. |
| What are customers worth? | £6.69M expected revenue in 12 months, or £2.23M margin at an **assumed** 35% margin. |
| What should we do? | With £5,000: contact 2,790 customers with matched offers. The **simulated projection** is £23.7k net benefit, 39% more than the best simple rule. No campaign was run and nothing was saved in reality. |

## Dataset

[UCI Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii): 1,067,371 invoice lines, December 2009 to December 2011, licence CC BY 4.0. After cleaning: 770,543 sales lines from 5,839 customers.

The raw file (45 MB) is **not in this repository**. `python run_pipeline.py` downloads it from UCI and checks its SHA-256 fingerprint. If the download fails, get the ZIP from the link above and save it, without unpacking, as `data/raw/online_retail_ii.zip`. Details: [docs/DATA.md](docs/DATA.md).

## Technologies

| Area | Tools |
|---|---|
| Data and SQL | Python 3.12, pandas, NumPy, DuckDB |
| Statistics and models | scikit-learn, lifelines, statsmodels, SciPy |
| Dashboards | Power BI (DAX, TMDL), Plotly, Matplotlib |
| Quality | pytest (50 tests), 10 data checks, pinned versions |

## Architecture

```mermaid
flowchart LR
    A[UCI Excel file] --> B[Clean and validate<br/>pandas]
    B --> C[SQL warehouse<br/>DuckDB]
    C --> D[Cohorts and<br/>survival]
    C --> E[Customer<br/>lifetime value]
    C --> F[90-day<br/>lapse model]
    E --> G[Budget optimizer]
    F --> G
    D --> H[Power BI and<br/>browser dashboard]
    G --> H
```

## Key methods

| Method | What it does | Verified result |
|---|---|---|
| Duplicate check | Compares 8 columns between the two overlapping Excel sheets | 22,523 lines removed; every one has an identical twin |
| Cohort analysis (SQL) | Tracks 23 monthly groups of new customers | Month-1 retention 20.9%, month-12 18.4% |
| Kaplan-Meier survival | Measures time to lapse and to the second order | 59% lapse directly after the first order |
| BG/NBD and Gamma-Gamma | Forecasts orders and value per customer | Rank correlation 0.635 on a 12-month test |
| Logistic regression | Predicts 90-day lapse risk, tested on a later period | ROC-AUC 0.767 (0.744-0.788) |
| Out-of-fold seasonal calibration | Corrects the probability level | Average error 13.1 to 2.0 points (3.9 with a stricter check) |
| Greedy budget optimizer | Picks the best offer per customer within the budget | £23.7k simulated net benefit |

## What is real, what is assumed

| Real (from the data) | Assumed or simulated (in `src/config.py`) |
|---|---|
| Orders, dates, revenue, countries, refunds | Gross margin 35%, discount rate 10% |
| Lapse rates, retention, survival, model test scores | Offer costs and offer effects (never tested on real customers) |
| Spending of customers who lapsed and later returned | Campaign budget of £5,000 |

## Limitations

* **CLV:** good for ranking customers, not for exact amounts. A simple rule had a slightly lower average error (548 against 552), and the raw 12-month forecast was about 35% too high before correction. The correction comes from one year and could not be tested on another.
* **Cox survival model:** weak. Concordance is 0.574 on newer customers (0.5 is guessing). Use it to describe patterns, not to predict.
* **90-day lapse model:** useful ranking (test ROC-AUC 0.767). The seasonal correction worked on one autumn; the winter version used for the live scores cannot be tested yet.
* **Campaign plan:** offer effects, costs and margin are assumptions. An A/B test is needed before spending money.
* **Age:** the data is from 2009-2011. The method can be reused; the numbers cannot.

## Installation and execution

Python 3.12 is recommended. If your project folder is inside OneDrive, keep the virtual environment outside it, so OneDrive does not sync thousands of files.

```powershell
git clone https://github.com/P927942/customer-churn-retention-analytics.git
```
```powershell
cd customer-churn-retention-analytics
```
```powershell
python -m venv $HOME\.venvs\customer-churn
```
```powershell
& $HOME\.venvs\customer-churn\Scripts\Activate.ps1
```
```powershell
pip install -r requirements.txt
```
```powershell
python run_pipeline.py
```
```powershell
python -m pytest
```

The first run downloads the 45 MB dataset from UCI and reads the Excel file (about 2 minutes plus the download). Later runs use a cached copy and take about 1 minute. Run the pipeline before the tests: some tests check its output. To restart from one stage: `python run_pipeline.py --from-stage clv`. For all stage names: `python run_pipeline.py --list`.

If PowerShell blocks `Activate.ps1`, skip that step and call `& $HOME\.venvs\customer-churn\Scripts\python.exe run_pipeline.py` directly.

## Open the dashboards

* **Browser version:** download the repository and open `dashboard/dashboard.html`. It works offline and has six pages with filters.
* **Power BI, quick view:** open `powerbi/ChurnRetention.pbix`. The data is inside the file, so it opens on any computer.
* **Power BI, source files:** open `powerbi/ChurnRetention.pbip` and set the `DataFolder` parameter once. Follow [powerbi/BUILD_GUIDE.md](powerbi/BUILD_GUIDE.md).

Tested in Power BI Desktop 2.161 on 23 December 2026: data refresh, all six pages, the Market filter, both relationships, and all 29 measures against values calculated in pandas.

## Folder guide

| Path | Content |
|---|---|
| `run_pipeline.py` | Runs all 13 stages |
| `src/` | Python code, one file per stage; settings in `config.py` |
| `sql/` | Core tables, cohorts, RFM segments and 9 interview-style queries |
| `tests/` | 50 automated tests |
| `notebooks/project_walkthrough.ipynb` | Guided tour of the results |
| `reports/` | `figures/` (charts), `tables/` (CSV), `metrics/` (JSON) |
| `powerbi/` | Finished `.pbix`, Power BI project, star schema CSVs, DAX list, guide |
| `dashboard/` | Browser dashboard and its template |
| `docs/DATA.md` | Source, licence, data dictionary, dataset choice |
| `PROJECT_EVALUATION.md` | Tests, metrics, findings, limitations |
| `THIRD_PARTY_NOTICES.md` | Credits and licences |

## Data credit

Chen, D. (2012). *Online Retail II* [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D. Licence: CC BY 4.0. The files here contain cleaned and aggregated data derived from it.
The test file `tests/fixtures/cdnow_summary.csv` is the public CDNOW sample, copied from the MIT-licensed `lifetimes` package. Full notices: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
