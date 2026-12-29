"""CAT nightly pipeline (CAT-05, CAT-06).

Sources -> ingestion -> intake check -> pseudonymisation -> cleaning -> transformation
-> integration -> validation, bias and privacy gates -> publication -> retention and audit.

It starts at 01:30 Kampala time and handles the business day that has just ended, so
branches have fresh figures before opening. The tasks only call src/data/steps.py; no
business logic lives here.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from airflow.sdk import Param, chain, dag, get_current_context, task, task_group

KAMPALA = ZoneInfo("Africa/Kampala")


def context():
    """Build the run context: a chosen date if one was given, otherwise yesterday in Kampala."""
    from src.data.store import RunContext
    airflow = get_current_context()
    chosen = airflow["params"].get("run_date")
    if chosen:
        run_date = date.fromisoformat(chosen)
    else:
        run_date = (airflow["dag_run"].run_after.astimezone(KAMPALA) - timedelta(days=1)).date()
    return RunContext(run_date, airflow["dag_run"].run_id)


def step(name: str, **options):
    """Wrap one function from src/data/steps.py as an Airflow task."""
    @task(task_id=name, **options)
    def call():
        from src.data import steps  # imported at run time so the scheduler parses the DAG quickly
        getattr(steps, name)(context())
    return call()


@dag(
    dag_id="cat_nightly_pipeline",
    schedule="30 1 * * *",
    start_date=datetime(2026, 1, 1, tzinfo=KAMPALA),
    catchup=False,
    max_active_runs=1,      # one run at a time: runs share the raw store and the published tables
    dagrun_timeout=timedelta(hours=3),
    default_args={"owner": "data-analysts", "retries": 2, "retry_delay": timedelta(minutes=5)},
    params={"run_date": Param(None, type=["null", "string"], format="date", description="Business date to process; blank means yesterday")},
    tags=["cat", "cash", "nightly"],
    doc_md=__doc__,
)
def cat_nightly_pipeline():
    @task(task_id="ingest")
    def ingest(source: str):
        from src.data import steps
        steps.ingest(context(), source)

    @task_group(group_id="clean")
    def clean_group():
        for name in ("clean_cash_flows", "clean_calendar", "clean_transactions", "clean_mobile_money"):
            step(name)

    @task_group(group_id="transform")
    def transform_group():
        for name in ("build_cash_features", "build_behaviour_features"):
            step(name)

    # A gate that fails will fail again, so it is not retried: the owner is told at once.
    gates = [step(name, retries=0) for name in ("validate_curated", "check_bias", "scan_pii")]

    chain(
        ingest.expand(source=["cash_flows", "customers", "transactions", "mobile_money"]),
        step("validate_intake", retries=0),
        step("pseudonymise"),
        clean_group(),
        transform_group(),
        step("integrate"),
        gates,
        step("publish"),
        step("apply_retention"),
        step("close_run"),
    )


cat_nightly_pipeline()
