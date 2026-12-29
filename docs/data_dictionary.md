# Data dictionary (CAT-03)

The source is one Excel workbook, saved as `data/raw/branch_cash_planning.xlsx`. It is simulated and illustrative. Amounts are in Uganda shillings (UGX).

## Sources

| Dataset | Sheet | What it holds | Frequency | M12 source |
|---|---|---|---|---|
| `monthly_data` | Monthly Data | Counter and ATM deposits and withdrawals per branch, count and value | Monthly | Branch and ATM cash flows |
| `daily_cash_position` | Daily Cash Position | Opening cash, top-ups, inflows, outflows, transfers, closing cash, status | Daily | Branch and ATM cash flows; mobile money (super-agent withdrawals) |
| `transactions` | Individual Transactions | One row per transaction, one branch only | Per transaction | Customer transaction behaviour |
| `transfers` | Interbranch Transfers | Emergency cash moved between branches, with distance | As needed | Branch and ATM cash flows |
| `regulatory_limits` | Regulatory Limits | Cash caps and reporting threshold | On rule change | Reference |

M12's calendar source (holidays, festivals, paydays) is not in the workbook, so event effects cannot be modelled from it yet.

## Outputs

**`gold.branch_cash_daily`**, one row per branch per day. Power BI reads the view `gold.vw_dashboard_feed`.

| Field | Meaning |
|---|---|
| `branch`, `date` | Key |
| `area_type` | Kampala or Upcountry |
| `scenario`, `status` | Shortage, Surplus or Adequate; what happened that day |
| `opening`, `replenishment`, `inflows`, `outflows`, `closing` | Cash movement |
| `super_agent` | Part of outflows: bulk withdrawals by mobile money super agents |
| `emergency_in`, `lent_out`, `transfers_in`, `n_transfers`, `avg_distance_km` | Emergency transfers |
| `shortfall`, `shortage` | Cash short before transfers; whether the branch had to borrow |
| `net_outflow`, `outflow_lag7`, `day_of_week` | Features; the lag is blank in the first week |
| `days_of_cover` | Closing cash divided by the branch's average daily outflow |
| `inflow_unreconciled` | Daily inflows differ from Monthly Data by more than 2% |
| `fix`, `is_estimated` | Whether a value was reported, recovered or estimated |

**`gold.branch_cash_monthly`**, one row per branch per month: the monthly sheet plus `total_outflow`, `total_inflow` and `net_flow`.
