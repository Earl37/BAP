"""Load the validated table into DuckDB and expose the view that Power BI reads."""
from __future__ import annotations

import duckdb

from src.governance.store import Store

VIEW = """
CREATE OR REPLACE VIEW gold.vw_dashboard_feed AS
SELECT date, branch_id, region, area_type, deposits, withdrawals, net_demand, net_demand_avg28,
       replenishment, closing_balance, cash_out, is_estimated,
       CASE WHEN cash_out THEN 'shortage'
            WHEN closing_balance < 1.0 * GREATEST(net_demand_avg28, 0) THEN 'low'
            ELSE 'ok' END AS cash_status
FROM gold.branch_cash_daily
"""


def publish(store: Store) -> dict:
    df = store.read("silver/branch_cash_staged")
    store.write(df, "gold/branch_cash_daily", detail="promoted after validation")
    db = store.root / "gold" / "cat_warehouse.duckdb"
    with duckdb.connect(str(db)) as con:
        con.register("incoming", df)
        con.execute("CREATE SCHEMA IF NOT EXISTS gold")
        con.execute("CREATE OR REPLACE TABLE gold.branch_cash_daily AS SELECT * FROM incoming")
        con.execute(VIEW)
        n = con.execute("SELECT count(*) FROM gold.vw_dashboard_feed").fetchone()[0]
    store.log("PUBLISH", "gold.vw_dashboard_feed", n, "Power BI feed refreshed")
    return {"rows": n}
