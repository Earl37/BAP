# Data dictionary

Covers the four data sources named in the project report (M12), the branch reference table, and the final output. Machine-readable versions of ownership and location are in [`config/datasets.yaml`](../config/datasets.yaml).

M12 names the sources but not their fields. The field lists below are a proposal, to be confirmed with each data owner (CAT-03).

## Sources

| ID | Source (M12) | Origin | Type | Format | Frequency | Personal data | Owner |
|---|---|---|---|---|---|---|---|
| DS1 | Branch and ATM cash flows | Core banking, ATM switch | Structured, internal | CSV | Daily | No | Head of Operations |
| DS2 | Calendar of holidays, festivals, paydays and school fees | Public notices | Structured, external | CSV | Yearly, updated when notices change | No | Head of Treasury |
| DS3 | Customer transaction behaviour | Core banking, CRM | Structured, internal | CSV | Transactions daily; profiles as a snapshot | **Yes** | Head of Marketing |
| DS4 | Mobile money activity | Provider or central bank feed | Semi-structured, external | JSON | Daily | No (regional totals) | Head of Treasury |
| REF | Branches | Operations | Reference | CSV | When the network changes | No | Head of Operations |

## DS1 Branch and ATM cash flows

| Field | Type | Meaning | Rule |
|---|---|---|---|
| location_id | text | Branch (`BR001`) or ATM (`BR001-ATM1`) | In the branch list |
| location_type | text | `BRANCH` or `ATM` | |
| business_date | date | Day the figures describe | One row for each location and day |
| opening_balance_ugx | number | Cash at start of day | ≥ 0 |
| deposits_ugx | number | Cash paid in | ≥ 0 |
| withdrawals_ugx | number | Cash paid out | ≥ 0 |
| replenishment_ugx | number | Cash delivered by CIT | ≥ 0 |
| closing_balance_ugx | number | Cash at end of day | Must equal opening + deposits + replenishment − withdrawals |
| cash_out_flag | 0/1 | 1 if the location ran out of cash | |
| extracted_at | timestamp | When the row left the source system | The latest wins |

## DS2 Calendar

| Field | Type | Meaning |
|---|---|---|
| start_date, end_date | date | First and last day of the event |
| event_type | text | `public_holiday`, `religious_festival` or `school_fees` |
| event_name | text | Name of the event |
| scope | text | `national`; regional events can be added |

Holiday dates come from [Office Holidays](https://www.officeholidays.com/countries/uganda/2026); check Eid dates against the official notice. School-fee windows are an assumption: the week before and the week of each term start, using term dates [in the revised 2026 calendar](https://www.kampalaedgetimes.com/ugandas-revised-2026-school-academic-year/), which moved Term I to 10 February. Paydays are assumed to run from the 25th to the 2nd (`config/params.yaml`).

## DS3 Customer transaction behaviour

| Field | Table | Personal data | Treatment |
|---|---|---|---|
| customer_id | both | Direct identifier | Keyed hash |
| full_name, national_id, phone, email, home_address | customers | Direct identifiers | Removed |
| date_of_birth | customers | Indirect | Age band, restricted fairness table only |
| gender | customers | Protected | Restricted fairness table only |
| home_branch_id | customers | Low | Kept |
| opened_on | customers | Indirect | Year only |
| transaction_id | transactions | Low | Used to remove duplicates, then dropped |
| account_no, counterparty_phone, narration | transactions | Direct, or may contain names | Removed |
| txn_timestamp | transactions | Indirect | Date only |
| channel, direction, amount_ugx | transactions | Behaviour | Kept under the hashed key |

## DS4 Mobile money activity

| Field | Type | Meaning |
|---|---|---|
| date | date | Day of activity |
| region | text | Central, Eastern, Northern or Western |
| txn_count | integer | Number of transactions |
| txn_value_ugx | number | Total value; some files hold it as text with commas |

## Final output: `fact_cash_position_daily`

One row for each branch or ATM and day. Format: Parquet, and a DuckDB warehouse table. Refreshed nightly.

| Field | Meaning | From |
|---|---|---|
| location_id, branch_id, location_type, branch_name, region, area_type | Where | REF |
| business_date, day_of_week | When | DS1 |
| opening_balance_ugx, deposits_ugx, withdrawals_ugx, replenishment_ugx, closing_balance_ugx | Cleaned daily figures | DS1 |
| net_withdrawals_ugx | Withdrawals − deposits | DS1 |
| cash_out_flag | Location ran out of cash | DS1 |
| is_reported | Withdrawals and deposits were both supplied | DS1 |
| repair | `none`, `filled_from_balance`, `corrected_from_balance` or `estimated` | DS1 |
| **demand_adjusted_ugx** | **Forecast target.** Withdrawals, lifted to the usual level on days the cash ran out | DS1 |
| is_demand_adjusted | The target was lifted | DS1 |
| demand_lag_1, demand_mean_7, demand_mean_28, demand_same_day_last_week | Earlier demand, never the same day | DS1 |
| is_holiday, event_name, days_to_holiday, is_payday_window, is_school_fees | Calendar drivers | DS2 |
| mobile_money_7d_ugx | Regional mean over the previous 7 days | DS4 |
| digital_share_28d | Share of digital transactions in the region, previous 28 days; blank under 10 customers | DS3 |
| run_id | Run that produced the row | |

## Dashboard views

| View | For |
|---|---|
| `vw_branch_dashboard` | Branch managers: balances, days of cover, low-cash alert |
| `vw_treasury_network` | Treasury: cash held, net flow, deliveries, sites short |
| `vw_compliance_fairness` | Compliance: monthly availability and completeness by area |

## Second output: `segment_cash_behaviour`

Groups of 10 or more customers by region, area type and usage (mostly cash, mixed, mostly digital). Published only after the bias check passes or Compliance signs off.

**Area types are an assumption.** Urban, semi-urban and rural labels in `config/reference/branches.csv` describe each branch's assumed customer area and need confirming by Operations. The rural parity results depend on them.
