"""Nightly CAT pipeline (CAT-05): ingest, clean, transform, integrate, validate, publish.

Each task calls one stage of `python -m src.pipeline`, so the same code runs in Airflow, in Docker
and on a laptop. Validation is a gate: if it fails, publish never runs and yesterday's
dashboard feed stays in place.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, TaskGroup

HOME = os.getenv("CAT_HOME", "/opt/cat")
PYTHON = os.getenv("CAT_PYTHON", "/opt/cat-venv/bin/python")
log = logging.getLogger(__name__)
SOURCES = ["monthly_data", "daily_cash_position", "transactions", "transfers", "regulatory_limits"]


def alert(context):
    """Hook for the bank's own channel; for now the failure is written to the task log."""
    ti = context["task_instance"]
    log.error("CAT pipeline: %s failed in %s", ti.task_id, context["run_id"])


def stage(task_id: str, args: str | None = None, **kwargs) -> BashOperator:
    return BashOperator(
        task_id=task_id,
        bash_command=f"{PYTHON} -m src.pipeline {args or task_id}",
        cwd=HOME,
        env={"CAT_RUN_ID": "{{ run_id }}", "CAT_ACTOR": "svc_cat_pipeline"},
        append_env=True,
        **kwargs,
    )


with DAG(
    dag_id="cat_nightly_pipeline",
    description="Branch cash data: planning workbook to validated dashboard table",
    schedule="0 2 * * *",  # finishes well before branches open
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    default_args={"owner": "data-analysts", "retries": 2, "retry_delay": timedelta(minutes=5),
                  "execution_timeout": timedelta(minutes=30), "on_failure_callback": alert},
    tags=["CAT", "treasury"],
) as dag:
    with TaskGroup("ingest", tooltip="Schema contract, checksum, IDs hashed") as ingest:
        for source in SOURCES:
            stage(source, f"ingest --source {source}")

    clean = stage("clean")
    transform = stage("transform")
    integrate = stage("integrate")
    validate = stage("validate_gx", "validate", retries=0)  # bad data will not fix itself on retry
    bias = stage("bias_suite", "bias")
    publish = stage("publish")
    access = stage("access_test")
    retention = stage("retention_check", "retention")
    audit = stage("verify_audit_log", "audit", trigger_rule="all_done", retries=0)

    ingest >> clean >> transform >> integrate >> validate >> bias >> publish
    publish >> [access, retention] >> audit
