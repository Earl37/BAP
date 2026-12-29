"""Great Expectations suites and checkpoints.

- branch_reconciliation   report only: do the source sheets agree, and are M12 targets met?
- transactions_pseudonymised   gate: no raw IDs may get past ingestion
- gold_branch_cash_daily   gate: nothing is published unless every check passes
"""
from __future__ import annotations

import os

os.environ.setdefault("GX_ANALYTICS_ENABLED", "false")

import great_expectations as gx
import great_expectations.expectations as gxe

from src.governance.store import ROOT, Store, load_config


def reconciliation_suite(n_branches: int):
    cfg = load_config("pipeline")
    gap, kpi = cfg["reconciliation"]["max_gap_pct"], cfg["kpi"]
    return [
        gxe.ExpectTableRowCountToEqual(value=n_branches),
        gxe.ExpectColumnValuesToBeBetween(column="completeness", min_value=kpi["completeness_target"]),
        gxe.ExpectColumnValuesToBeBetween(column="outflow_gap_pct", min_value=-gap, max_value=gap),
        gxe.ExpectColumnValuesToBeBetween(column="inflow_gap_pct", min_value=-gap, max_value=gap),
        gxe.ExpectColumnValuesToBeBetween(column="shortage_rate", max_value=kpi["max_shortage_rate"]),
    ]


def transactions_suite():
    cols = ["Txn ID", "Date", "Part of Day", "Branch", "Channel", "Mode", "Type", "Account Type", "Teller / ATM ID",
            "Amount (UGX)", "Over UGX 20m report threshold?", "Over BoU 2027 OTC cap?"]
    return [
        gxe.ExpectTableColumnsToMatchSet(column_set=cols, exact_match=True),
        gxe.ExpectColumnValuesToMatchRegex(column="Txn ID", regex=r"^T-[0-9a-f]{16}$"),
        gxe.ExpectColumnValuesToMatchRegex(column="Teller / ATM ID", regex=r"^(?:S-[0-9a-f]{16}|ATM-.+)$"),
        gxe.ExpectColumnValuesToBeUnique(column="Txn ID"),
        gxe.ExpectColumnValuesToBeBetween(column="Amount (UGX)", min_value=1),
    ]


def gold_suite(n_branches: int):
    return [
        gxe.ExpectCompoundColumnsToBeUnique(column_list=["branch", "date"]),
        gxe.ExpectColumnUniqueValueCountToBeBetween(column="branch", min_value=n_branches, max_value=n_branches),
        *[gxe.ExpectColumnValuesToNotBeNull(column=c) for c in ["inflows", "outflows", "closing", "area_type"]],
        *[gxe.ExpectColumnValuesToBeBetween(column=c, min_value=0) for c in ["inflows", "outflows", "closing"]],
        gxe.ExpectColumnValuesToBeBetween(column="balance_gap", min_value=-2000, max_value=2000),
        gxe.ExpectColumnValuesToBeBetween(column="transfer_gap", min_value=-2000, max_value=2000),
        gxe.ExpectColumnValuesToBeInSet(column="area_type", value_set=["Kampala", "Upcountry"]),
        gxe.ExpectColumnMeanToBeBetween(column="is_estimated", max_value=0.02),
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
    r = next(iter(res.run_results.values()))
    checks = [{"check": x.expectation_config.type,
               "column": x.expectation_config.kwargs.get("column", "table"),
               "passed": bool(x.success),
               "unexpected": int(x.result.get("unexpected_count") or 0)} for x in r.results]
    return {"suite": name, "success": bool(res.success), "checks": checks}


def validate(store: Store) -> dict:
    context = gx.get_context(mode="file", project_root_dir=os.getenv("CAT_GX_DIR", str(ROOT)))
    context.variables.progress_bars = {"globally": False}
    rec = store.read("silver/branch_reconciliation")
    tx = store.read("bronze/transactions")
    gold = store.read("silver/branch_cash_staged")
    measured = ~gold["is_estimated"]
    gold = gold.assign(
        is_estimated=gold["is_estimated"].astype(int),
        balance_gap=(gold["opening"] + gold["replenishment"] + gold["inflows"] + gold["emergency_in"]
                     - gold["lent_out"] - gold["outflows"] - gold["closing"]).where(measured, 0),
        transfer_gap=(gold["transfers_in"] - gold["emergency_in"]).where(measured, 0))
    n = store.read("silver/monthly_data")["Branch"].nunique()
    results = [_run(context, "branch_reconciliation", rec, reconciliation_suite(n)),
               _run(context, "transactions_pseudonymised", tx, transactions_suite()),
               _run(context, "gold_branch_cash_daily", gold, gold_suite(n))]
    context.build_data_docs()
    for r in results:
        ok = sum(c["passed"] for c in r["checks"])
        gate = r["suite"] != "branch_reconciliation"
        store.log("VALIDATE", r["suite"], detail=f"{ok}/{len(r['checks'])} checks passed",
                  status="OK" if r["success"] else ("FAILED" if gate else "WARN"))
    blocked = [r["suite"] for r in results[1:] if not r["success"]]
    return {"suites": results, "blocked": blocked}
