"""Runs where Airflow is installed (the Docker image and CI)."""
from pathlib import Path

import pytest

pytest.importorskip("airflow")


def test_dag_loads_and_gates_are_in_order():
    from airflow.dag_processing.dagbag import DagBag
    bag = DagBag(str(Path(__file__).resolve().parents[1] / "pipelines/airflow_dags"))
    assert bag.import_errors == {}
    dag = bag.dags["cat_nightly_pipeline"]
    before = lambda task: dag.get_task(task).get_flat_relative_ids(upstream=True)  # noqa: E731
    assert {"validate_intake", "pseudonymise"} <= before("clean.clean_transactions")
    assert {"validate_curated", "check_bias", "scan_pii"} <= before("publish")
    assert "publish" in before("close_run")
