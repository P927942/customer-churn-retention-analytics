# Data documentation

## Why this dataset

| Dataset | Real dates | Revenue | Licence | Decision |
|---|---|---|---|---|
| **UCI Online Retail II** | Yes, every invoice has a timestamp | Yes, quantity x price | CC BY 4.0, clear | **Selected** |
| IBM Telco Churn | No, one snapshot with a tenure number | Monthly charge | Not clearly stated for the data file | Rejected: described as fictional, and real cohorts are impossible without dates |
| KKBox (Kaggle) | Yes | Yes | Competition rules and a Kaggle login | Rejected: other people could not reproduce the project easily |

Trade-off: this is a **non-contractual** business. Nobody cancels a subscription, so churn is not recorded. We measure *inactivity* instead (see "Lapse definition").

## Source

* Page: https://archive.ics.uci.edu/dataset/502/online+retail+ii
* DOI: 10.24432/C5CG6D. Licence: CC BY 4.0 (credit the author).
* File: one Excel workbook with 2 sheets, 1,067,371 rows. The code checks the SHA-256 fingerprint of the download.
* Business: UK online shop for all-occasion giftware. Many customers are wholesalers.

## Raw columns

| Raw name | Our name | Meaning |
|---|---|---|
| Invoice | invoice_no | Invoice number. "C" at the start means cancellation |
| StockCode | stock_code | Product code. Real products start with 5 digits |
| Description | description | Product name |
| Quantity | quantity | Units; negative for returns |
| InvoiceDate | invoice_ts | Date and time |
| Price | unit_price | Price per unit in GBP |
| Customer ID | customer_id | Customer number; missing in 22.8% of rows |
| Country | country | Customer's country |

## Cleaning result

| Step | Rows removed | Why |
|---|---|---|
| Same record in both sheets | 22,523 | 1-9 Dec 2010 is in both sheets. Every line has a twin with 8 equal columns. Net value £377,488 |
| Exact duplicate lines | 11,812 | Same invoice, product, quantity, price and time |
| No customer ID | 235,151 | We cannot follow an unknown customer |
| Purchase reversed by manual credit | 22 | Includes a £38,970 mistake that was reversed 3 minutes later |
| Non-product codes | 3,651 | Postage, manual entries, bank charges, tests |
| Zero price | 60 | Free items or corrections |
| Purchase cancelled in full | 12,046 | Both the sale and its cancellation are removed. Includes orders of £168,470 and £77,184 |
| Partial refunds | 11,563 | Moved to a separate `refunds` table |
| **Kept** | **770,543 sales lines** | 5,839 customers, £16.48M gross and £16.32M net revenue |

Effects to remember:
* Lines without a customer ID carried about 14% of positive sales value. Our revenue is therefore lower than total company revenue.
* Copies **between** the two sheets are proven: 22,523 of 22,523 lines have an identical twin. £309,524 of their value belongs to sales of identified customers, so this is the real effect on our analysis.
* Identical lines **inside** one invoice (11,812) are not proven copies. A cashier can scan an item twice. We follow the usual practice and remove them. Keeping them would raise sales by about 0.3%.
* Details: `reports/tables/duplicate_verification.csv`.

## Main tables

| Table | One row is | Important columns |
|---|---|---|
| `sales` | one product on one invoice | quantity, unit_price, line_revenue, order_date |
| `order_days` | one customer on one shopping day | revenue, units, distinct_products |
| `customer_summary` | one customer | first/last order, order_days, net_revenue, recency_days, is_lapsed |
| `cohort_retention` | one cohort in one month | cohort_size, active_customers, retention_rate |
| `rfm_segments` | one customer | r/f/m scores, rfm_segment |
| `customer_risk_value` | one active customer | churn_probability, value_if_kept, revenue_at_risk |

## Lapse definition

A customer has **lapsed** after more than 90 days without an order.
* 80.5% of all repeat orders arrive within 90 days, so a longer silence is unusual.
* The next-90-days label fits several times into two years of data.
* It is inactivity, not confirmed loss: 54% of silences that reach 90 days end within the next 180 days.
* Results for 60, 120 and 180 days are in `reports/tables/survival_churn_window_sensitivity.csv`.

## Time limits of the data

* **Left truncation:** history starts on 1 December 2009. Customers seen in that month mostly existed before. They are excluded from cohort averages and survival analysis.
* **Partial month:** December 2011 has 9 days, so it is excluded from retention comparisons.
* **Age:** the data is from 2009-2011. The method transfers to other companies; the numbers do not.

## Business scenario

We act as analysts for this shop on 9 December 2011. The marketing team has £5,000 for one retention campaign and asks who should get which offer. The scenario, budget, offers, costs and effects are invented and labelled as simulated. The customers and orders are real.
