-- Dashboard feeds. Power BI reads these views, never the tables behind them.
CREATE VIEW vw_branch_dashboard AS
SELECT business_date, branch_id, branch_name, location_id, location_type,
       opening_balance_ugx, deposits_ugx, withdrawals_ugx, replenishment_ugx, closing_balance_ugx,
       demand_mean_7 AS usual_daily_demand_ugx,
       closing_balance_ugx / NULLIF(demand_mean_7, 0) AS days_of_cover,
       closing_balance_ugx < demand_mean_7 AS low_cash_alert,
       repair <> 'none' AS contains_repaired_figure
FROM fact_cash_position_daily;

CREATE VIEW vw_treasury_network AS
SELECT business_date, region, area_type,
       SUM(closing_balance_ugx) AS cash_held_ugx, SUM(net_withdrawals_ugx) AS net_withdrawals_ugx,
       SUM(replenishment_ugx) AS deliveries_ugx, SUM(cash_out_flag) AS sites_short
FROM fact_cash_position_daily GROUP BY ALL;

CREATE VIEW vw_compliance_fairness AS
SELECT date_trunc('month', business_date) AS month, area_type,
       1 - AVG(cash_out_flag) AS cash_availability, AVG(cash_out_flag) AS shortage_rate,
       AVG(CAST(is_reported AS INTEGER)) AS data_completeness
FROM fact_cash_position_daily GROUP BY ALL;
