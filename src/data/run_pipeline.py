"""Run the whole pipeline without Airflow. Same steps, same order as the DAG.

python -m src.data.run_pipeline --run-date 2026-11-30
"""
from __future__ import annotations

import argparse
import logging
import time
from datetime import date, datetime

from src.data import steps
from src.data.store import RunContext

ORDER = [
    *[(f"ingest_{s}", lambda ctx, s=s: steps.ingest(ctx, s)) for s in steps.INTAKE],
    *[(f.__name__, f) for f in (
        steps.validate_intake, steps.pseudonymise,
        steps.clean_cash_flows, steps.clean_calendar, steps.clean_transactions, steps.clean_mobile_money,
        steps.build_cash_features, steps.build_behaviour_features, steps.integrate,
        steps.validate_curated, steps.check_bias, steps.scan_pii, steps.publish, steps.apply_retention, steps.close_run)],
]


def run(run_date: date, run_id: str | None = None) -> RunContext:
    ctx = RunContext(run_date, run_id or f"cli-{run_date}-{datetime.now():%Y%m%d%H%M%S%f}")
    for name, step in ORDER:
        start = time.perf_counter()
        step(ctx)
        logging.getLogger("cat").info("%-26s done in %5.2fs", name, time.perf_counter() - start)
    return ctx


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("great_expectations").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-date", type=date.fromisoformat, default=date(2026, 11, 30))
    run(parser.parse_args().run_date)
