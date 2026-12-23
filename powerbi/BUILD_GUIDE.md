# Power BI guide

## Two versions

| File | Use it for | Needs the CSV files? |
|---|---|---|
| `ChurnRetention.pbix` | Showing the dashboard. Data is inside the file | No |
| `ChurnRetention.pbip` | Seeing or changing the source files | Yes |

## Quick view

1. Install Power BI Desktop (free, from the Microsoft Store). You do not need to sign in to open the file.
2. Double-click `ChurnRetention.pbix`.

## Open and refresh the project version

1. Double-click `ChurnRetention.pbip`. The six pages open, but the cards show *(Blank)*. This is normal: the data is not loaded yet.
2. Go to *Home > Transform data* (click the small arrow) *> Edit parameters*.
3. Set **DataFolder** to the full path of the `powerbi\data` folder on your computer, for example `D:\Projects\Customer_Churn\powerbi\data`. A backslash at the end is allowed but not needed. Click **OK**.
4. Click **Apply changes** in the yellow bar, or **Refresh now**. Wait until 7 tables are loaded (about 20 seconds).
5. If the bar "There are pending changes in your queries" is still there, click **Apply changes** once.
6. If Power BI asks about privacy levels, choose *Organizational* for the folder.

*Without step 2:* the default value is `C:\ChurnRetention\powerbi\data`. If you copy the `powerbi` folder to `C:\ChurnRetention`, it works directly.

## Check that everything is correct

1. **Rows:** *Table view* (left side): `dim_customer` 5,839, `dim_date` 761, `fact_orders` 32,717, `fact_cohort` 325, `fact_recommendation` 23.
2. **Relationships:** *Model view*: `fact_orders` > `dim_customer` (customer_id) and `fact_orders` > `dim_date` (date). The other four tables stand alone on purpose.
3. **Cards:** compare with this table. All 29 values are in `expected_measure_values.csv`.

| Page | Cards |
|---|---|
| Executive Overview | 5,839 customers, £16.3M, 50.7%, £6.7M, £1.4M |
| Churn (90-Day Lapse) | 2,876 active, 2,963 lapsed, 50.7%, 57.4% |
| Cohort Retention | 20.9%, 18.4% |
| Customer Lifetime Value | £6.7M, £2.2M, £381, £504 |
| Customer Segmentation | 5,839, £16.3M, 32,717 |
| Revenue at Risk | £1.4M, £81.9K, £5,000, £23.7K, 4.73x |

4. **Filter:** on page 1 choose Market = International. You should see 513 customers, £2.7M, 47.0%, £1.1M and £159.1K.
5. **Drill:** on the revenue chart, click the two-arrow icon to go from year to quarter to month.
6. *File > Save as > Power BI file (.pbix)*.

Four measures are blank in a card without a filter: Revenue Previous Month, Revenue Growth %, Survival Probability and Strategy Net Benefit (Simulated). A total would have no meaning, for example the sum of rival strategies.

Large numbers follow the number style of your Windows region. With Indian settings you see 1,63,20,906 instead of 16,320,906.

## What was tested

Power BI Desktop 2.161.851.0, 23 December 2026:

| Check | Result |
|---|---|
| Project opens, 7 tables load | Pass |
| 29 measures against pandas | 29 of 29 equal |
| 6 pages looked at with data | Pass after repairs |
| Market filter | Equal to pandas |
| Drill from year to quarter | Works |
| Both relationships, orders without customer or date | Work; 0 orphans |
| Different data folder, with a backslash at the end | Refresh works |
| `.pbix` opened while the CSV folder was missing | Opens with data |

**Not tested:** publishing to the Power BI website, scheduled refresh, phone layout, a second physical computer, and the Country and RFM filters by hand.

## Pages

| Page | Visuals | Interaction |
|---|---|---|
| Executive Overview | 5 cards, revenue over time, revenue by market | Drill year > quarter > month and market > country |
| Churn (90-Day Lapse) | 4 cards, lapse rate by segment, survival curve | Click a segment. The survival curve is fixed |
| Cohort Retention | 2 cards, heatmap | No filters: the data is already summed per month |
| Customer Lifetime Value | 4 cards, CLV by segment, customer table | Sort by future value |
| Customer Segmentation | 3 cards, segment size, segment profile | Click to filter |
| Revenue at Risk | 5 cards, risk x value matrix, strategies, ranked actions | Strategy and action tables are fixed |

Everything about campaigns is a **simulated projection**. No campaign was run.

## Data model

Star schema: `dim_customer` and `dim_date` describe *who* and *when*. `fact_orders` holds events. `fact_cohort`, `fact_survival`, `fact_recommendation` and `fact_strategy` hold finished results.

If you rerun the pipeline with other settings, the `.pbip` files are written again, but the `.pbix` is not. Refresh and save it again.
