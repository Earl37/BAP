"""Great Expectations suites and the function that runs them.

The same cash quality suite runs on the raw data (as a measurement) and on the finished
table (as a gate), so the two results show what cleaning achieved.
"""
from __future__ import annotations

import os

os.environ.setdefault("GX_ANALYTICS_ENABLED", "false")   # no usage data leaves the bank

import great_expectations as gx  # noqa: E402
import great_expectations.expectations as gxe  # noqa: E402
import pandas as pd  # noqa: E402

MONEY = ["opening_balance_ugx", "deposits_ugx", "withdrawals_ugx", "replenishment_ugx", "closing_balance_ugx"]


class ValidationFailed(RuntimeError):
    pass


def intake_suite(required_columns: list[str]) -> list:
    """Raw gate: is this the file we agreed to receive?"""
    return [gxe.ExpectTableRowCountToBeBetween(min_value=1, severity="critical"),
            *[gxe.ExpectColumnToExist(column=c, severity="critical") for c in required_columns]]


def freshness_suite(run_date) -> list:
    """Stop if the day's returns have not arrived. Without this, cleaning would fill the gap with estimates."""
    day = pd.Timestamp(run_date)
    return [gxe.ExpectColumnMaxToBeBetween(column="business_date", min_value=day, max_value=day, severity="critical")]


def cash_quality_suite(sites: list[str], tolerance: float, severity: str) -> list:
    return [
        gxe.ExpectColumnValuesToNotBeNull(column="business_date", severity=severity),
        gxe.ExpectColumnValuesToBeInSet(column="location_id", value_set=sites, severity=severity),
        gxe.ExpectCompoundColumnsToBeUnique(column_list=["location_id", "business_date"], severity=severity),
        *[gxe.ExpectColumnValuesToNotBeNull(column=c, severity=severity) for c in MONEY],
        *[gxe.ExpectColumnValuesToBeBetween(column=c, min_value=0, severity=severity) for c in MONEY],
        gxe.ExpectColumnValuesToBeBetween(column="balance_gap_ugx", min_value=-tolerance, max_value=tolerance, severity=severity),
    ]


def curated_extra_suite(completeness_target: float) -> list:
    return [
        gxe.ExpectColumnValuesToBeInSet(column="area_type", value_set=["urban", "semi-urban", "rural"], severity="critical"),
        gxe.ExpectColumnPairValuesAToBeGreaterThanB(column_A="demand_adjusted_ugx", column_B="withdrawals_ugx", or_equal=True, severity="critical"),
        gxe.ExpectColumnValuesToNotBeNull(column="is_payday_window", severity="critical"),
        gxe.ExpectColumnValuesToNotBeNull(column="demand_mean_7", mostly=0.95, severity="critical"),
        gxe.ExpectColumnValuesToNotBeNull(column="mobile_money_7d_ugx", mostly=0.95, severity="warning"),
        gxe.ExpectColumnValuesToBeBetween(column="digital_share_28d", min_value=0, max_value=1, severity="critical"),
        # M12 KPI. A warning, because late branch returns should alert the owner, not stop every branch's feed.
        gxe.ExpectColumnMeanToBeBetween(column="is_reported_num", min_value=completeness_target, severity="warning"),
    ]


def with_checks(df: pd.DataFrame) -> pd.DataFrame:
    """Add helper columns that only the checks use."""
    out = df.copy()
    out["balance_gap_ugx"] = (out["opening_balance_ugx"] + out["deposits_ugx"] + out["replenishment_ugx"]
                              - out["withdrawals_ugx"] - out["closing_balance_ugx"])
    if "is_reported" in out:
        out["is_reported_num"] = out["is_reported"].astype(int)
    return out


def run_suite(df: pd.DataFrame, expectations: list, name: str) -> dict:
    """Run a suite and return a short, privacy-safe summary. Failing values are not copied into it."""
    context = gx.get_context(mode="ephemeral")
    context.variables.progress_bars = {"globally": False}
    batch = context.data_sources.add_pandas(name).add_dataframe_asset(name).add_batch_definition_whole_dataframe(name)
    suite = context.suites.add(gx.ExpectationSuite(name=name, expectations=expectations))
    definition = context.validation_definitions.add(gx.ValidationDefinition(name=name, data=batch, suite=suite))
    outcome = definition.run(batch_parameters={"dataframe": df}).to_json_dict()
    checks = []
    for r in outcome["results"]:
        config, detail = r["expectation_config"], r["result"]
        if r["exception_info"].get("raised_exception"):
            detail = {"observed_value": r["exception_info"].get("exception_message")}
        checks.append({
            "expectation": config["type"],
            "column": config["kwargs"].get("column") or config["kwargs"].get("column_list") or config["kwargs"].get("column_A"),
            "severity": config["severity"], "passed": r["success"],
            "failing_rows": detail.get("unexpected_count"),
            "failing_percent": None if detail.get("unexpected_percent") is None else round(detail["unexpected_percent"], 3),
            "observed": detail.get("observed_value"),
        })
    failed = [c for c in checks if not c["passed"]]
    return {"suite": name, "rows": len(df), "checks": len(checks), "passed": len(checks) - len(failed),
            "critical_failures": sum(c["severity"] == "critical" for c in failed),
            "warnings": sum(c["severity"] != "critical" for c in failed), "results": checks}


def require_pass(summary: dict) -> None:
    if summary["critical_failures"]:
        names = [f"{c['expectation']}({c['column']})" for c in summary["results"] if not c["passed"] and c["severity"] == "critical"]
        raise ValidationFailed(f"{summary['suite']}: {len(names)} critical checks failed: {', '.join(names)}")
