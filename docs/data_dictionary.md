# Data dictionary (CAT-03)

M12 names four data sources. The branch register is reference data that joins them. Everything in this repository is synthetic, and amounts are in local currency units.

## Sources

| Source | What it holds | Format | Frequency | Rows in demo | Owner |
|---|---|---|---|---|---|
| `cash_flows` | Branch and ATM deposits, withdrawals, replenishments, closing balance | CSV | Nightly | 80,916 | Operations |
| `calendar` | Public holidays, festivals, paydays, school-fee periods | JSON | Yearly, updated when dates change | 1,096 | Treasury |
| `customer_transactions` | Customer transaction behaviour, with identifiers | CSV | Nightly | 200,000 | IT Department (raw), Data Analysts (after ingestion) |
| `mobile_money` | Mobile money cash-in and cash-out by branch area | JSON lines | Daily | 43,422 | Data Analysts |
| `branch_register` | Region, urban/semi-urban/rural, customers served | CSV | When a branch changes | 40 | Operations |

Formats, frequencies and owners are proposals until the data access agreement (RAID item D1) is signed.

## Output: `gold.branch_cash_daily`

One row per branch per day, 42,600 rows. Power BI reads the view `gold.vw_dashboard_feed`.

| Field | Meaning | Comes from |
|---|---|---|
| `branch_id`, `date` | Key | cash_flows |
| `region`, `area_type` | Location; area type is used for fairness monitoring | branch_register |
| `deposits`, `withdrawals`, `replenishment`, `closing_balance` | Branch counter plus ATM | cash_flows |
| `net_demand` | Withdrawals minus deposits | derived |
| `net_demand_lag7`, `net_demand_avg28` | Same day last week; mean of the previous 28 days | derived, past data only |
| `cash_out` | A cash point ended the day at zero | derived |
| `is_estimated` | At least one input was estimated because the feed was missing | cleaning |
| `is_payday`, `is_public_holiday`, `is_festival`, `is_school_fees` | Demand drivers | calendar |
| `mm_cash_in`, `mm_cash_out` | Mobile money in the branch area | mobile_money |
| `digital_share` | Share of transactions on mobile or card, previous month, groups of 10+ only | customer_transactions, aggregated |
| `digital_share_filled` | Share was missing or hidden, so the peer-area median was used | derived |
| `day_of_week` | 0 is Monday | derived |
