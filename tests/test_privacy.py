import json
import re

import pandas as pd
import pytest

from src.data import anonymise
from src.data.anonymise import PrivacyError
from src.data.audit import AuditLog
from src.data.store import AccessDenied, RunContext, load_yaml, secret
from tests.conftest import RUN_DATE


def test_pseudonyms_are_stable_but_depend_on_the_key():
    assert anonymise.pseudonym("C1", b"a") == anonymise.pseudonym(" C1 ", b"a") != anonymise.pseudonym("C1", b"b")


def test_a_new_source_column_stops_the_run():
    with pytest.raises(PrivacyError, match="religion"):
        anonymise.check_rules_cover(pd.DataFrame(columns=["customer_id", "religion"]), load_yaml("pii_rules.yaml")["customers"], "customers")


def test_rare_combinations_are_removed_from_the_fairness_table(home):
    branches = pd.read_csv(home / "config/reference/branches.csv")
    raw = pd.DataFrame({"customer_id": [f"C{i}" for i in range(13)], "gender": ["F"] * 12 + ["M"],
                        "date_of_birth": "1995-01-01", "home_branch_id": "BR001"})
    table, removed = anonymise.fairness_table(raw, branches, pd.Timestamp("2026-11-30"), [[18, 30], [31, 59]], 10)
    assert removed == 1 and set(table["gender"]) == {"F"} and list(table.columns) == ["gender", "age_band", "region"]


def test_scan_finds_personal_data():
    rules = load_yaml("pii_rules.yaml")
    bad = pd.DataFrame({"note": ["call 0772123456", "a.b@example.com"], "phone": ["x", "y"]})
    assert len(anonymise.scan_for_pii(bad, rules)) == 3
    assert anonymise.scan_for_pii(pd.DataFrame({"branch_name": ["Gulu"], "ugx": [250772123456]}), rules) == []


def test_no_raw_identifier_reaches_any_later_file(finished, home):
    people = pd.read_csv(home / "data/external/source_systems/customers/2026-01-01.csv", dtype=str)
    secrets = set(people[["customer_id", "full_name", "national_id", "phone", "email"]].to_numpy().ravel())
    files = [*home.glob("data/interim/**/*.parquet"), *home.glob("data/processed/*.parquet"), *home.glob("data/restricted/**/*.parquet")]
    assert len(files) > 300
    for file in files:
        df = pd.read_parquet(file)
        for column in df.select_dtypes(include=["object", "string"]):
            assert secrets.isdisjoint(df[column].dropna().unique()), (file, column)
    text = (home / "logs/privacy_audit.jsonl").read_text() + "".join(p.read_text() for p in home.glob("reports/runs/**/*.json"))
    assert not re.search(r"\+2567\d{8}|@example\.com|C1\d{5}\b", text)


@pytest.mark.parametrize("role, dataset, purpose", [
    ("data_analyst", "raw_customers", "cash_forecasting"),              # analysts never see identities
    ("marketing", "fact_cash_position_daily", "approved_marketing"),    # outside marketing's list
    ("treasury", "fact_cash_position_daily", "credit_scoring"),         # purpose not approved
    ("someone_else", "branches", "cash_forecasting"),                   # unknown role
])
def test_refused_access_is_blocked_and_logged(finished, role, dataset, purpose):
    with pytest.raises(AccessDenied):
        finished.store("test", role, purpose).read(dataset)
    last = finished.audit.events()[-1]
    assert (last["outcome"], last["role"], last["dataset"]) == ("denied", role, dataset)


def test_branch_manager_sees_only_the_named_branch(finished):
    store = finished.store("test", "branch_manager", "cash_forecasting")
    assert set(store.read("fact_cash_position_daily", row_filter="BR015")["branch_id"]) == {"BR015"}
    with pytest.raises(AccessDenied):
        store.read("fact_cash_position_daily")


def tamper_edit(lines): lines[1] = lines[1].replace("read", "none")
def tamper_delete(lines): del lines[1]
def tamper_cut_end(lines): del lines[-1]
def tamper_reorder(lines): lines[0], lines[1] = lines[1], lines[0]


@pytest.mark.parametrize("tamper", [tamper_edit, tamper_delete, tamper_cut_end, tamper_reorder])
def test_audit_log_tampering_is_detected(tmp_path, tamper):
    log = AuditLog(tmp_path / "a.jsonl", b"key")
    for i in range(4):
        log.record(action="read", dataset=f"d{i}")
    assert log.verify()[0]
    lines = log.path.read_text().splitlines()
    tamper(lines)
    log.path.write_text("\n".join(lines) + "\n")
    assert not log.verify()[0]


def test_keys_are_required_outside_demo_mode(monkeypatch):
    monkeypatch.setenv("CAT_ENV", "production")
    monkeypatch.delenv("CAT_PSEUDONYM_KEY", raising=False)
    with pytest.raises(RuntimeError):
        secret("CAT_PSEUDONYM_KEY")


def test_every_step_left_an_audit_trail(finished):
    steps = {e["step"] for e in finished.audit.events(finished.run_id)}
    assert {"ingest_cash_flows", "pseudonymise", "integrate", "check_bias", "publish"} <= steps
    assert json.loads((RunContext(RUN_DATE, "x").report_dir / "audit_summary.json").read_text())["log_intact"]
