import json
import shutil

import pandas as pd
import pytest

from src.data.anonymise import DROP, PHONE, suppress_small_groups
from src.data.validation import validate
from src.fairness.bias_suite import representation
from src.governance.audit import AuditLog
from src.governance.store import Store

KEY = ["branch_id", "point_type", "date"]


def test_recovered_values_equal_the_truth(run):
    store, truth, _ = run
    truth = truth.assign(date=pd.to_datetime(truth["date"]).astype("datetime64[ns]"))
    m = store.read("silver/cash_flows").merge(truth, on=KEY, suffixes=("", "_true"))
    rec = m[m["fix"] == "recovered"]
    assert len(rec) > 1000
    assert (rec["withdrawals"] - rec["withdrawals_true"]).abs().max() <= 1
    untouched = m[m["fix"] == "none"]
    assert (untouched["withdrawals"] - untouched["withdrawals_true"]).abs().max() == 0


def test_one_row_per_branch_day(run):
    gold = run[0].read("gold/branch_cash_daily")
    assert not gold.duplicated(["branch_id", "date"]).any()
    assert gold["branch_id"].nunique() == 40


def test_no_identifiers_after_ingestion(run):
    store = run[0]
    raw = store.read("raw/customer_transactions")
    secrets = set()
    for c in [*DROP, "customer_id"]:
        secrets |= set(raw[c].astype(str))
    for zone in ("bronze", "silver", "gold"):
        for f in (store.root / zone).glob("*.parquet"):
            df = pd.read_parquet(f)
            assert not set(DROP + ["customer_id", "date_of_birth"]) & set(df.columns), f
            for c in df.select_dtypes(["object", "string"]):
                values = set(df[c].dropna().astype(str))
                assert not values & secrets, (f, c)
                if c == "narration":
                    assert not any(PHONE.search(v) for v in values), f


def test_small_groups_are_hidden():
    df = pd.DataFrame({"n": [9, 10], "v": [0.4, 0.5]})
    out = suppress_small_groups(df, "n", ["v"], 10)
    assert pd.isna(out["v"][0]) and out["n"][0] == 0 and out["v"][1] == 0.5


def test_gates_pass_and_raw_suite_fails(run):
    s = {x["suite"]: x["success"] for x in run[2]["validate"]["suites"]}
    assert s == {"raw_cash_flows": False, "customer_pseudonymised": True, "gold_branch_cash_daily": True}


def test_gate_blocks_bad_data(run, tmp_path, monkeypatch):
    shutil.copytree(run[0].root, tmp_path / "data")
    monkeypatch.setenv("CAT_GX_DIR", str(tmp_path))
    store = Store(root=tmp_path / "data")
    df = store.read("silver/branch_cash_staged")
    df.loc[0, "withdrawals"] = -5
    store.write(df, "silver/branch_cash_staged")
    assert validate(store)["blocked"] == ["gold_branch_cash_daily"]


def test_forbidden_reads_are_refused_and_logged(run):
    store = run[0]
    with pytest.raises(PermissionError):
        Store(role="marketing", purpose="approved_marketing", root=store.root).read("raw/customer_transactions")
    with pytest.raises(PermissionError):
        Store(role="treasury", purpose="personal_interest", root=store.root).read("gold/branch_cash_daily")
    last = json.loads(store.audit.path.read_text().splitlines()[-1])
    assert last["status"] == "DENIED" and last["detail"] == "purpose not approved"


def test_branch_manager_sees_only_own_branch(run):
    df = Store(role="branch_manager", root=run[0].root).read("gold/branch_cash_daily", branch_id="BR-007")
    assert set(df["branch_id"]) == {"BR-007"}


def test_editing_the_audit_log_is_detected(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl")
    for i in range(3):
        log.record(role="r", action="READ", dataset=f"d{i}", purpose="p")
    assert log.verify()[0]
    log.path.write_text(log.path.read_text().replace('"d1"', '"dX"'))
    assert log.verify() == (False, "chain broken at entry 2")


def test_representation_ratio():
    r = representation(pd.Series({"a": 0.9}), pd.Series({"a": 0.6, "b": 0.4}))
    assert r["a"] == 1.5 and r["b"] == 0


def test_bias_suite_flags_rural_gap(run):
    flagged = {(c["check"], c["group"]) for c in run[2]["bias"]["checks"] if c["flag"]}
    assert ("customers vs register", "rural") in flagged
