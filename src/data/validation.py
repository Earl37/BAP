"""Great Expectations suites and checkpoints.

- raw_cash_flows   report only: shows how bad the source feed is
- customer_pseudonymised   gate: no identifiers may get past ingestion
- gold_branch_cash_daily   gate: nothing is published unless every check passes
"""
from __future__ import annotations

import os

os.environ.setdefault("GX_ANALYTICS_ENABLED", "false")

import great_expectations as gx  # noqa: E402
import great_expectations.expectations as gxe  # noqa: E402

from src.governance.store import ROOT, Store, load_config  # noqa: E402

FLOW_NUM = ["deposits", "withdrawals", "replenishment", "closing_balance"]


def raw_suite():
    return [
        gxe.ExpectColumnValuesToMatchRegex(column="branch_id", regex=r"^BR-\d{3}$"),
        gxe.ExpectColumnValuesToMatchRegex(column="date", regex=r"^\d{4}-\d{2}-\d{2}$"),
        gxe.ExpectCompoundColumnsToBeUnique(column_list=["branch_id", "point_type", "date"]),
        gxe.ExpectColumnValuesToNotBeNull(column="withdrawals"),
        gxe.ExpectColumnValuesToBeBetween(column="withdrawals", min_value=0, max_value=1_000_000),
        gxe.ExpectColumnValuesToBeInSet(column="point_type", value_set=["BRANCH", "ATM"]),
        gxe.ExpectColumnValuesToBeBetween(column="closing_balance", min_value=0),
    ]


def customer_suite():
    cols = ["txn_id", "customer_key", "gender", "age_band", "branch_id", "date", "channel", "amount", "narration"]
    return [
        gxe.ExpectTableColumnsToMatchSet(column_set=cols, exact_match=True),
        gxe.ExpectColumnValuesToMatchRegex(column="customer_key", regex=r"^[0-9a-f]{64}$"),
        gxe.ExpectColumnValuesToNotMatchRegex(column="narration", regex=r"\d{6,}"),
        gxe.ExpectColumnValuesToBeInSet(column="age_band", value_set=["18-29", "30-44", "45-59", "60+"]),
        gxe.ExpectColumnValuesToBeUnique(column="txn_id"),
    ]


def gold_suite(n_branches: int):
    return [
        gxe.ExpectCompoundColumnsToBeUnique(column_list=["branch_id", "date"]),
        gxe.ExpectColumnUniqueValueCountToBeBetween(column="branch_id", min_value=n_branches, max_value=n_branches),
        *[gxe.ExpectColumnValuesToNotBeNull(column=c) for c in
          ["withdrawals", "deposits", "net_demand_lag7", "net_demand_avg28", "mm_cash_out", "digital_share"]],
        gxe.ExpectColumnValuesToBeBetween(column="withdrawals", min_value=0, max_value=1_000_000),
        gxe.ExpectColumnValuesToBeBetween(column="closing_balance", min_value=0),
        gxe.ExpectColumnValuesToBeBetween(column="digital_share", min_value=0, max_value=1),
        gxe.ExpectColumnValuesToBeInSet(column="area_type", value_set=["urban", "semi_urban", "rural"]),
        gxe.ExpectColumnValuesToMatchRegex(column="branch_id", regex=r"^BR-\d{3}$"),
        gxe.ExpectColumnMeanToBeBetween(column="is_estimated", max_value=0.10),
    ]


def _run(context, name, df, expectations):
    asset_src = context.data_sources.add_or_update_pandas(name)
    batch = asset_src.add_dataframe_asset(name).add_batch_definition_whole_dataframe("full_table")
    suite = context.suites.add_or_update(gx.ExpectationSuite(name=name, expectations=expectations))
    vd = context.validation_definitions.add_or_update(gx.ValidationDefinition(name=name, data=batch, suite=suite))
    cp = context.checkpoints.add_or_update(gx.Checkpoint(
        name=name, validation_definitions=[vd], result_format="SUMMARY",
        actions=[gx.checkpoint.UpdateDataDocsAction(name="docs")]))
    res = cp.run(batch_parameters={"dataframe": df})
    r = list(res.run_results.values())[0]
    checks = [{"check": x.expectation_config.type,
               "column": x.expectation_config.kwargs.get("column", "table"),
               "passed": bool(x.success),
               "unexpected": int(x.result.get("unexpected_count") or 0)} for x in r.results]
    return {"suite": name, "success": bool(res.success), "checks": checks}


def validate(store: Store) -> dict:
    context = gx.get_context(mode="file", project_root_dir=os.getenv("CAT_GX_DIR", str(ROOT)))
    context.variables.progress_bars = {"globally": False}
    raw = store.read("bronze/cash_flows")
    cust = store.read("bronze/customer_transactions")
    gold = store.read("silver/branch_cash_staged")
    n = sum(load_config("pipeline")["branches"].values())
    gold = gold.assign(is_estimated=gold["is_estimated"].astype(int))
    results = [_run(context, "raw_cash_flows", raw, raw_suite()),
               _run(context, "customer_pseudonymised", cust, customer_suite()),
               _run(context, "gold_branch_cash_daily", gold, gold_suite(n))]
    context.build_data_docs()
    for r in results:
        ok = sum(c["passed"] for c in r["checks"])
        gate = r["suite"] != "raw_cash_flows"
        store.log("VALIDATE", r["suite"], detail=f"{ok}/{len(r['checks'])} checks passed",
                  status="OK" if r["success"] else ("FAILED" if gate else "WARN"))
    blocked = [r["suite"] for r in results[1:] if not r["success"]]
    return {"suites": results, "blocked": blocked}
