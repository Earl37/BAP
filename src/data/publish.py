"""Load the validated tables into DuckDB and expose the view that Power BI reads."""
from __future__ import annotations

import duckdb

from src.governance.store import Store

VIEW = """
CREATE OR REPLACE VIEW gold.vw_dashboard_feed AS
SELECT date, branch, area_type, scenario, opening, replenishment, inflows, outflows, net_outflow, super_agent,
       emergency_in, lent_out, closing, days_of_cover, shortage, inflow_unreconciled, is_estimated, status
FROM gold.branch_cash_daily
"""


def publish(store: Store) -> dict:
    tables = {"branch_cash_daily": store.read("silver/branch_cash_staged"),
              "branch_cash_monthly": store.read("silver/branch_month_staged")}
    for name, df in tables.items():
        store.write(df, f"gold/{name}", detail="promoted after validation")
    with duckdb.connect(str(store.root / "gold" / "cat_warehouse.duckdb")) as con:
        con.execute("CREATE SCHEMA IF NOT EXISTS gold")
        con.execute("DROP VIEW IF EXISTS gold.vw_dashboard_feed")
        for name, df in tables.items():
            con.register("incoming", df)
            con.execute(f"CREATE OR REPLACE TABLE gold.{name} AS SELECT * FROM incoming")
        con.execute(VIEW)
        n = con.execute("SELECT count(*) FROM gold.vw_dashboard_feed").fetchone()[0]
    store.log("PUBLISH", "gold.vw_dashboard_feed", n, "Power BI feed refreshed")
    return {"daily_rows": n, "monthly_rows": len(tables["branch_cash_monthly"])}
