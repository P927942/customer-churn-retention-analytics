# Project evaluation

All numbers come from files in `reports/`. Money is in GBP. Anything based on offer effects or margin is marked **simulated**: it is a projection, not money that was really saved.

**Words used here:** "lapse" = no order for more than 90 days. It is inactivity, not confirmed loss.

## 1. How the project was tested

| Layer | Method | Result |
|---|---|---|
| Data | 10 automatic checks; the pipeline stops on failure | 10 of 10 pass |
| Code | 50 pytest tests: hand-calculated examples, leakage checks, brute-force comparison | 50 of 50 pass |
| Clean install | New environment with only `requirements.txt`, full run from the raw file, then all tests | Passes |
| SQL | Customer and cohort tables recalculated in pandas | Equal |
| Notebook | Executed from top to bottom | No errors |
| Dashboard | Browser page recalculates cohorts in JavaScript | Equal to Python: 20.9%, 21.1%, 18.4%, 18.4% for months 1, 3, 6, 12 |
| CLV formulas | Published CDNOW parameters, and the `lifetimes` library | Parameters within 1% (BG/NBD) and 2% (Gamma-Gamma); same formulas differ by less than 1e-12 |
| Optimizer | Compared with a theoretical upper limit | 0.001% below the limit |
| Power BI files | Microsoft JSON schemas (61 files) and TMDL library | 0 errors |
| Power BI Desktop | Version 2.161: refresh, 6 pages, Market filter, 2 relationships, 29 measures against pandas | 29 of 29 equal (largest difference 0.0001%, from rounding in the CSV files) |
| Reproducibility | Full run from the raw file in a separate folder, compared with the project folder | 143 of 144 output files byte-identical. The other one stores run times |

## 2. Cohort retention

23 cohorts are compared (January 2010 to November 2011; December 2009 is excluded).

| Month after first order | 1 | 3 | 6 | 12 |
|---|---|---|---|---|
| Customers active in that month | 20.9% | 21.1% | 18.4% | 18.4% |

* The critical drop is immediately after the first order. Later retention stays between 13% and 23%.
* Retention rises again around month 12 because customers return for the same season.
* January-June 2011 cohorts retained slightly less than January-June 2010 cohorts (20.2% against 22.1% in months 1-3). The difference is **not statistically significant** (p = 0.07).

## 3. Survival analysis

4,888 customers, 3,989 first lapses, 18% censored.

| Measure | Result |
|---|---|
| Lapse directly after the first order | 59% |
| No lapse yet after 180 days / 365 days | 19.0% / 6.2% |
| Median time to first lapse, for customers who passed day 90 | 175 days |
| Second order within 30 / 90 / 180 / 365 days | 17% / 42% / 58% / 70% |
| Median time to second order | 126 days |

Do **not** quote "median survival is 90 days". It is only the effect of the 90-day definition.

Cox model (facts known on day 1):

| Feature | Hazard ratio | 95% interval | Constant effect over time? |
|---|---|---|---|
| Log first order value | 0.87 | 0.84-0.92 | Yes |
| Log number of products | 0.92 | 0.89-0.97 | Yes |
| UK customer | 0.98 (not significant) | 0.88-1.09 | Yes |
| Acquired Sep-Nov | 1.28 | 1.19-1.38 | **No** |

The autumn effect breaks the proportional hazards rule. We therefore split time: the ratio is 1.32 in the first 180 days and 0.91 (not significant) later. 

**Limitation:** concordance on newer customers is only 0.574, and 0.5 is guessing. The first order alone says little about the future. Use this model to describe patterns, not to predict or to target single customers. The hazard ratios are associations, not causes.

## 4. Customer lifetime value

180-day holdout (June to December 2011):

| Method | MAE | RMSE | Total bias | Rank correlation | Revenue found in top 10% |
|---|---|---|---|---|---|
| **BG/NBD + Gamma-Gamma** | 552 | 2,359 | -16.6% | **0.635** | **63.4%** |
| MBG/NBD + Gamma-Gamma | 554 | 2,383 | -16.5% | 0.635 | 63.4% |
| Past spending rate | 697 | **2,223** | +26.9% | 0.584 | 60.7% |
| Last 180 days repeated | **548** | 2,652 | -30.7% | 0.570 | 61.9% |

The model **ranks** customers best and has the smallest total bias of the different approaches. It does **not** win on MAE or RMSE.

365-day backtest from December 2010: actual revenue was only **74%** of the raw forecast. The model sees the autumn peak and expects it to continue. We therefore multiply the forecast by a factor for each customer group:

| Group | Factor |
|---|---|
| Active, repeat | 0.83 |
| Lapsed, repeat | 0.51 |
| Lapsed, one-time | 0.42 |
| Active, one-time | 0.30 |

This lowered the 12-month forecast from £8.79M to **£6.69M**. Rough cross-check: £6.69M is 84% of the last year's revenue, and in the previous year the same ratio was 80%. 

**Limitations of the CLV forecast**
* £6.69M is an estimate, not a promise. The factors come from **one** year and could not be tested on a second one.
* For single customers the error is large (MAE £552 over 180 days, almost the same as a simple rule). Use CLV to rank customers and groups.
* The £2.23M margin depends on an assumed 35% margin.
* The model assumes a constant buying speed, but this shop is strongly seasonal.

## 5. 90-day lapse model

Population: customers active at a cutoff date. Target: no order in the next 90 days. Training: 10,408 rows from 5 cutoffs. Test: 1,901 customers at 10 September 2011, after all training labels ended.

| Model | CV ROC-AUC | Test ROC-AUC | Test PR-AUC | Precision | Recall | F1 | Test Brier |
|---|---|---|---|---|---|---|---|
| Constant rate | 0.500 | 0.500 | 0.309 | 0 | 0 | 0 | 0.238 |
| Recency only | 0.597 | 0.602 | 0.389 | 0.309 | 1.000 | 0.472 | 0.234 |
| **Logistic regression** | 0.764 | **0.767** | 0.570 | 0.427 | 0.891 | 0.577 | 0.194 |
| Gradient boosting | 0.765 | 0.763 | 0.565 | 0.436 | 0.874 | 0.582 | 0.191 |

* 95% interval of the test ROC-AUC: 0.744 to 0.788.
* The riskiest 10% of customers lapse 2.1 times as often as the average.
* Both strong models are tied in cross-validation (Brier difference 0.0004), so we use the one that is easier to explain. This tie rule was written after a first run had already shown both test scores. The test scores are nearly equal too, so the choice does not improve the reported result.

**Seasonal correction.** The lapse rate was 32% in autumn 2010, 61% in winter and 31% in autumn 2011. A model trained on all seasons gets the *level* wrong. We learn the error in autumn 2010 and apply it to autumn 2011.

*What was wrong before:* the first version measured the autumn 2010 error on customers that the model had been trained on. Such predictions look too good, so the method was not valid.
*What we do now:* customers are split into 5 groups. Each group is predicted by a model trained on the other 4 (out-of-fold). The shift **and** the threshold come only from these predictions. Autumn 2011 is used once, to measure the result.

| Test period (autumn 2011) | Before | **Out-of-fold correction** | Stricter check |
|---|---|---|---|
| Calibration error (average gap) | 13.1 points | **2.0 points** | 3.9 points |
| Brier score | 0.194 | **0.174** | 0.176 |
| Precision / recall / F1 | 0.43 / 0.89 / 0.58 | 0.48 / 0.79 / 0.60 | 0.51 / 0.70 / 0.59 |
| Threshold | 0.34 | 0.28 | 0.28 |

* *Stricter check:* the models saw neither the customer nor any autumn 2010 data. The gain is smaller but clear.
* 95% bootstrap intervals of the gain: 7.1 to 12.0 points in calibration error, 0.013 to 0.025 in Brier score.
* The old invalid method also gave 2.0 points. The number did not change much; the evidence behind it did.
* **ROC-AUC does not improve.** The correction changes the level, not the ranking.
* This is **one** test season. The live scores use the same method with winter 2010, and no later winter exists to test that. Average predicted risk is 57%.

## 6. Financial retention plan (simulated projection)

No campaign was run. Every "saved", "net benefit" and "ROI" below is a projection from assumed offer effects.

| Item | Value | Type |
|---|---|---|
| Active customers | 2,876 | Real |
| Expected 12-month revenue | £6.12M | Forecast |
| Revenue at risk | £1.42M (23%) | Forecast |
| Projected revenue saved | £81,922 | Simulated |
| Projected margin saved (35%) | £28,673 | Simulated |
| Planned campaign cost | £5,000 | Simulated |
| **Projected net benefit** | **£23,673** | Simulated |
| **Projected ROI** | **4.7x** | Simulated |

Top five actions (all 23 are in `reports/tables/retention_recommendations.csv`):

| Rank | Lapse risk / value | Offer | Customers | Kept before > after | At risk | Saved | Cost | Net | ROI |
|---|---|---|---|---|---|---|---|---|---|
| 1 | High / Medium | Free shipping | 220 | 27% > 33% | £178,144 | £14,252 | £952 | £4,036 | 4.2x |
| 2 | Medium / High | Account manager call | 64 | 54% > 61% | £90,178 | £13,527 | £960 | £3,774 | 3.9x |
| 3 | High / Low | Free shipping | 269 | 10% > 17% | £123,622 | £9,890 | £732 | £2,729 | 3.7x |
| 4 | Medium / High | Personalised email | 357 | 57% > 59% | £218,583 | £8,743 | £357 | £2,703 | 7.6x |
| 5 | Medium / Medium | Personalised email | 415 | 50% > 52% | £210,494 | £8,420 | £415 | £2,532 | 6.1x |

Same budget, other strategies:

| Strategy | Net benefit (simulated) |
|---|---|
| **Optimized plan** | **£23,673** |
| Personalised email to everyone (costs £2,876) | £16,978 |
| Highest revenue at risk first | £11,520 |
| Highest CLV first | £9,285 |
| Reminder email to everyone (costs £719) | £9,208 |
| Highest past revenue first | £8,737 |
| Random customers | £5,915 |
| Highest lapse risk first | £5,662 |

The fair claim is **+39%** against the best simple rule. "Contact the highest risk first", the usual use of such a model, is worse than random here, because the riskiest customers are often worth little.

**Uncertainty.** With 10,000 random draws from the assumed ranges, net benefit is between £14,783 and £33,630 (5th to 95th percentile). With low effects and 25% margin it is £1,444. The plan breaks even if only 16% of each assumed effect is real. This shows safety *inside our assumptions*; it does not prove that the offers work.

**Can the effects be proven?** Customers needed per test group for 80% power: voucher 449, free shipping 652, manager call 741, personalised email 8,454, reminder email 31,618. The shop has 2,876 active customers. So email effects of 2-4% **cannot be proven** here with one test. Free shipping can be tested first.

## 7. Business insights

1. **Win the second order.** 59% lapse directly after the first. A welcome offer in the first 90 days targets the largest leak.
2. **Protect the top 10%.** They bring 63% of net revenue.
3. **Do not panic in winter.** A high lapse rate from December to March is partly normal seasonality.
4. **Do not give vouchers to everyone.** A 10% voucher for all active customers would *lose* £13,800 (simulated), mostly because loyal customers would use it too.
5. **Match the cost to the value.** Calls only for valuable customers, free shipping for risky medium customers, email for the rest.

## 8. Problems found and fixed

| Problem | How it was found | Fix |
|---|---|---|
| Two Excel sheets overlap by 9 days | Profiling dates per sheet | Remove proven copies only (details below) |
| £38,970 order survived cleaning | One-time customer with a huge order | New rule for manual reversals |
| Median survival was exactly 90 days | Result looked too perfect | Added time to second order and a landmark analysis |
| CLV forecast above last year's total revenue | Sanity check, then 365-day backtest | Calibration factors |
| Lapse risk level wrong by 13 points | Calibration table | Seasonal correction |
| **Audit:** correction learned from training predictions | Code review | Out-of-fold predictions, stricter check, bootstrap intervals, new tests |
| **Audit:** overlap removed by date, without checking the rows | Code review | Row-by-row comparison of all 8 columns; new test |
| **Audit:** `statsmodels` missing in `requirements.txt` | Import scan and clean install | Added; a test now compares imports with the file |
| **Audit:** Power BI model contained a personal folder path | Search for user paths | Neutral `DataFolder` parameter; new test |
| **Audit:** Power BI report opened with no pages | Opening it in Desktop (the file checks had passed) | Added the base theme and the current format version |
| **Audit:** four measures showed totals without meaning, for example rival strategies added together | Checking all measures in Desktop | They stay blank until one item is selected |
| **Audit:** lapse rate blank instead of 0%, bands sorted High-Low-Medium, cut-off cards and table columns, filters that did nothing on the cohort page | Looking at every page | Fixed |
| First comparison showed +106% uplift | Baselines excluded a cheap email to everyone | Added it; uplift is now 39% |
| 1 of the first 41 tests failed | Mixed date formats in the test's own data | Fixed the test data; code was correct |
| Reruns differed by about 1 part in a million | Comparing two complete runs | Fixed row order and one SQL thread |
| pyarrow, calamine and scikit-learn 1.10 blocked by Windows Application Control | Import errors | DuckDB writes Parquet, openpyxl reads Excel, scikit-learn 1.7.2 |

**Overlap check in detail** (`reports/tables/duplicate_verification.csv`)

| Duplicate type | Lines | Net value | Of this, sales of identified customers |
|---|---|---|---|
| Same record in both sheets | 22,523 | £377,488 | £309,524 (14,445 lines) |
| Same record twice inside one sheet | 11,812 | £54,228 | £56,358 (11,610 lines) |

* All 22,523 lines from 1-9 December 2010 have an identical twin in the other sheet, and no line lacks one. They are proven copies.
* £377,488 is the effect on **all** raw lines. For the customers we analyse, the effect is £309,524.
* The second type is **not** proven. A cashier can scan the same item twice. We follow the usual practice and remove it. Keeping these lines would raise sales by about 0.3%.

## 9. Limitations

* **No causal proof.** Offer effects, costs and margin are assumptions. Only an A/B test can replace them.
* **Lapse is inactivity, not confirmed loss.** 54% of customers who reach 90 silent days return within the next 180.
* **Revenue at risk is an estimate.** Lapsed customers spend less later, but part of that is because they were less interested anyway. Saving such a customer may bring less than calculated.
* **Only two years.** Seasonal and CLV corrections each use one earlier season.
* **BG/NBD "probability alive" is too high for one-time buyers**, because the model does not let them leave. We do not use that number for decisions.
* **Repeated customers.** The same customer can be in training and in the later test. This is realistic, but the model was not tested on completely new customers.
* **Missing IDs.** 22.8% of raw lines have no customer.
* **Voucher cost is an expected value.** Real spending could be slightly above £5,000.
* **Power BI** was tested on one computer and one version. Not tested: the Power BI website (publishing), scheduled refresh, phone layout, and the Country and RFM filters by hand (they use the same table as Market).

## 10. Next improvements

1. Run an A/B test for free shipping and update the effect.
2. Use real product costs instead of one margin.
3. Add a third year to test the seasonal and CLV corrections.
4. Use uplift modelling after the first experiment, to find customers who react to an offer.
5. Add product categories as model features.
