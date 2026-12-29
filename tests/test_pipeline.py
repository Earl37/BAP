import json
import shutil

import pandas as pd
import pytest

from src.data.anonymise import CUSTOMER_PII, anonymise_transactions, suppress_small_groups
from src.data.stages import DAILY
from src.data.validation import validate
from src.fairness.bias_suite import representation
from src.governance.audit import AuditLog
from src.governance.store import Store

KEY = ["branch", "date"]


def test_recovered_values_equal_the_truth(run):
    store, truth, _ = run
    truth = truth.rename(columns=DAILY)
    truth["date"] = truth["date"].astype("datetime64[ns]")
    m = store.read("silver/daily_cash_position").merge(truth, on=KEY, suffixes=("", "_true"))
    rec = m[m["fix"] == "recovered"]
    assert len(rec) == 12
    assert (rec["outflows"] == rec["outflows_true"]).all()
    kept = m[m["fix"] == "none"]
    assert (kept["outflows"] == kept["outflows_true"]).all()


def test_planted_faults_are_counted(run):
    c = run[2]["clean"]
    assert (c["duplicates_removed"], c["branch_names_fixed"], c["missing_days"]) == (5, 6, 1)
    assert (c["missing_outflows"], c["negative_outflows"], c["balance_breaks"]) == (8, 4, 0)


def test_one_row_per_branch_day(run):
    gold = run[0].read("gold/branch_cash_daily")
    assert len(gold) == 450 and not gold.duplicated(KEY).any()


def test_unreconciled_inflows_are_found(run):
    assert {b["branch"] for b in run[2]["integrate"]["unreconciled"]} == {"Kampala - Branch 4", "Upcountry 8"}


def test_no_raw_ids_after_ingestion(run):
    store = run[0]
    raw = store.read("raw/transactions")
    terminals = raw["Teller / ATM ID"]
    secrets = set(raw["Txn ID"]) | set(terminals[terminals.str.startswith("TLR")])
    for zone in ("bronze", "silver", "gold"):
        for f in (store.root / zone).glob("*.parquet"):
            df = pd.read_parquet(f)
            for c in df.select_dtypes(["object", "string"]):
                assert not set(df[c].dropna().astype(str)) & secrets, (f, c)


def test_customer_identifiers_are_dropped(run):
    raw = run[0].read("raw/transactions").head(5).assign(**{c: "secret" for c in CUSTOMER_PII})
    out = anonymise_transactions(raw)
    assert not set(CUSTOMER_PII) & set(out.columns)


def test_small_groups_are_hidden():
    df = pd.DataFrame({"n": [9, 10], "v": [0.4, 0.5]})
    out = suppress_small_groups(df, "n", ["v"], 10)
    assert pd.isna(out["v"][0]) and out["n"][0] == 0 and out["v"][1] == 0.5


def test_gates_pass_and_reconciliation_fails(run):
    s = {x["suite"]: x["success"] for x in run[2]["validate"]["suites"]}
    assert s == {"branch_reconciliation": False, "transactions_pseudonymised": True, "gold_branch_cash_daily": True}


def test_gate_blocks_bad_data(run, tmp_path, monkeypatch):
    shutil.copytree(run[0].root, tmp_path / "data")
    monkeypatch.setenv("CAT_GX_DIR", str(tmp_path))
    store = Store(root=tmp_path / "data")
    df = store.read("silver/branch_cash_staged")
    df.loc[0, "outflows"] = -5
    store.write(df, "silver/branch_cash_staged")
    assert validate(store)["blocked"] == ["gold_branch_cash_daily"]


def test_forbidden_reads_are_refused_and_logged(run):
    store = run[0]
    with pytest.raises(PermissionError):
        Store(role="marketing", purpose="approved_marketing", root=store.root).read("raw/transactions")
    with pytest.raises(PermissionError):
        Store(role="treasury", purpose="personal_interest", root=store.root).read("gold/branch_cash_daily")
    last = json.loads(store.audit.path.read_text().splitlines()[-1])
    assert last["status"] == "DENIED" and last["detail"] == "purpose not approved"


def test_branch_manager_sees_only_own_branch(run):
    df = Store(role="branch_manager", root=run[0].root).read("gold/branch_cash_daily", branch="Upcountry 2")
    assert set(df["branch"]) == {"Upcountry 2"}


def test_editing_the_audit_log_is_detected(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl")
    for i in range(3):
        log.record(role="r", action="READ", dataset=f"d{i}", purpose="p")
    assert log.verify()[0]
    log.path.write_text(log.path.read_text().replace('"d1"', '"dX"'))
    assert log.verify() == (False, "chain broken at entry 2")


def test_bias_suite_flags_missing_upcountry_detail(run):
    r = representation(pd.Series({"a": 0.9}), pd.Series({"a": 0.6, "b": 0.4}))
    assert r["a"] == 1.5 and r["b"] == 0
    flagged = {(c["check"], c["group"]) for c in run[2]["bias"]["checks"] if c["flag"]}
    assert ("transaction detail vs all transactions", "Upcountry") in flagged
