"""Command line entry point. Airflow calls one stage at a time; `all` runs the lot.

    python -m src.pipeline all --generate
    python -m src.pipeline ingest --source cash_flows
"""
from __future__ import annotations

import argparse
import json
import sys

from src.data import publish, stages, validation
from src.data.generate_synthetic import generate
from src.fairness.bias_suite import run_suite
from src.governance.retention import enforce
from src.governance.store import Store, load_config

SOURCES = list(stages.CONTRACT)


FORBIDDEN = [("marketing", "raw/customer_transactions"), ("branch_manager", "silver/cash_flows"),
             ("data_analyst", "raw/customer_transactions")]


def access_test(store: Store) -> dict:
    """Nightly control test: try reads that policy forbids and confirm each is refused and logged."""
    leaks = []
    for role, dataset in FORBIDDEN:
        try:
            Store(role=role, root=store.root).read(dataset)
            leaks.append([role, dataset])
        except PermissionError:
            pass
    return {"attempted": len(FORBIDDEN), "refused": len(FORBIDDEN) - len(leaks), "leaks": leaks}


def run_stage(store: Store, stage: str, source: str | None = None, apply: bool = False) -> dict:
    if stage == "generate":
        generate(load_config("pipeline"), store.root / "raw")
        result = {"files": len(SOURCES)}
    elif stage == "ingest":
        result = {s: stages.ingest(store, s) for s in ([source] if source else SOURCES)}
    elif stage == "validate":
        result = validation.validate(store)
    elif stage == "bias":
        result = run_suite(store)
    elif stage == "publish":
        result = publish.publish(store)
    elif stage == "audit":
        ok, msg = store.audit.verify()
        result = {"intact": ok, "message": msg}
    elif stage == "access_test":
        result = access_test(store)
    elif stage == "retention":
        result = {"past_limit": enforce(store, apply)}
    else:
        result = getattr(stages, stage)(store)
    out = store.root / "metrics"
    out.mkdir(parents=True, exist_ok=True)
    name = f"{stage}_{source}" if source else stage
    (out / f"{name}.json").write_text(json.dumps(result, indent=2))
    if result.get("blocked"):
        raise SystemExit(f"BLOCKED: failed gates {result['blocked']}")
    if result.get("leaks"):
        raise SystemExit(f"ACCESS CONTROL FAILED: {result['leaks']}")
    if result.get("intact") is False:
        raise SystemExit(f"AUDIT LOG TAMPERED: {result['message']}")
    return result


ORDER = ["ingest", "clean", "transform", "integrate", "validate", "bias", "publish", "access_test", "retention",
         "audit"]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", choices=["all", "generate", *ORDER])
    p.add_argument("--source", choices=SOURCES)
    p.add_argument("--generate", action="store_true", help="make synthetic raw data first")
    p.add_argument("--apply", action="store_true", help="retention: really delete")
    a = p.parse_args(argv)
    store = Store()
    todo = (["generate"] if a.generate else []) + ORDER if a.stage == "all" else [a.stage]
    for s in todo:
        r = run_stage(store, s, a.source, a.apply)
        brief = {k: v for k, v in r.items() if k not in ("suites", "checks")}
        print(f"[{s}] {json.dumps(brief)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
