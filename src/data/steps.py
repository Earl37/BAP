"""The pipeline steps. Airflow and the command line both call these same functions.

Each step names the role it runs under, so it can only reach the data that role allows.
"""
from __future__ import annotations

from datetime import timedelta

import duckdb
import pandas as pd

from src.data import anonymise, clean, transform
from src.data import expectations as gxs
from src.data.store import ROOT, RunContext, load_yaml, secret
from src.fairness.representation import run_bias_suite

INTAKE = {
    "cash_flows": ["location_id", "business_date", "opening_balance_ugx", "deposits_ugx", "withdrawals_ugx",
                   "replenishment_ugx", "closing_balance_ugx", "cash_out_flag", "extracted_at"],
    "customers": ["customer_id", "home_branch_id", "opened_on", "date_of_birth", "gender"],
    "transactions": ["transaction_id", "customer_id", "txn_timestamp", "channel", "direction", "amount_ugx"],
    "mobile_money": ["date", "region", "txn_value_ugx"],
}
FORECAST = "cash_forecasting"


# 1 ---------- ingestion
def ingest(ctx: RunContext, source: str) -> None:
    ctx.store(f"ingest_{source}", "svc_ingest", FORECAST).copy_new_partitions(f"src_{source}", f"raw_{source}")


# 2 ---------- intake validation (raw gate)
def validate_intake(ctx: RunContext) -> None:
    quality = ctx.store("validate_intake", "svc_quality", "data_quality")
    privacy = ctx.store("validate_intake", "svc_privacy", "privacy_protection")
    report = {}
    for source, columns in INTAKE.items():
        store = privacy if source in ("customers", "transactions") else quality
        report[source] = gxs.run_suite(store.read(f"raw_{source}"), gxs.intake_suite(columns), f"intake_{source}")
    # Measure raw cash quality with the same suite the finished table must pass.
    sites = clean.location_table(quality.read("branches"))["location_id"].tolist()
    raw = quality.read("raw_cash_flows")
    typed = clean.standardise(raw).assign(location_id=raw["location_id"])
    report["cash_flows_quality"] = gxs.run_suite(
        gxs.with_checks(typed), gxs.cash_quality_suite(sites, ctx.params["cleaning"]["balance_tolerance_ugx"], "warning"), "raw_cash_quality")
    report["cash_flows_freshness"] = gxs.run_suite(typed, gxs.freshness_suite(ctx.run_date), "cash_flows_freshness")
    ctx.save_report("validation_intake.json", report)
    for source in [*INTAKE, "cash_flows_freshness"]:
        gxs.require_pass(report[source])


# 3 ---------- privacy: runs before any analyst-facing step
def pseudonymise(ctx: RunContext) -> None:
    store = ctx.store("pseudonymise", "svc_privacy", "privacy_protection")
    rules, key, cfg = load_yaml("pii_rules.yaml"), secret("CAT_PSEUDONYM_KEY"), ctx.params["privacy"]
    people = store.read("raw_customers")
    branches = store.read("branches")
    store.write("customers_pseudonymised", anonymise.pseudonymise_customers(people, rules["customers"], key),
                ["raw_customers"], "customer ID keyed-hashed; names, contacts, national ID, birth date and gender removed")
    # Only new days are processed, so the pseudonymised history outlives the raw files it came from.
    done = {f.stem for f in store.partitions("transactions_pseudonymised")}
    new = {day: anonymise.pseudonymise_transactions(tx, rules["transactions"], key)
           for day, tx in store.read_partitions("raw_transactions", skip=done).items()}
    store.write_partitions("transactions_pseudonymised", new, ["raw_transactions"], "customer ID keyed-hashed; account, phone and narration removed; time reduced to date")
    fairness, removed = anonymise.fairness_table(people, branches, pd.Timestamp(ctx.run_date), cfg["age_bands"], cfg["k_threshold"])
    store.write("fairness_demographics", fairness, ["raw_customers", "branches"],
                f"gender, age band and region only; no ID; {removed} people removed for missing data or groups under {cfg['k_threshold']}")


# 4 ---------- cleaning
def clean_cash_flows(ctx: RunContext) -> None:
    store, cfg = ctx.store("clean_cash_flows", "svc_transform", FORECAST), ctx.params["cleaning"]
    raw, sites = store.read("raw_cash_flows"), clean.location_table(store.read("branches"))
    days = _calendar(ctx, store.read("calendar"))
    df, quarantine, stats = clean.clean_cash_flows(raw, sites, days, ctx.run_date, cfg["balance_tolerance_ugx"], cfg["median_window_weeks"])
    store.write("clean_cash_flows", df, ["raw_cash_flows", "branches", "calendar"],
                "standardised, duplicates removed, gaps made visible, figures repaired from the cash balance identity")
    store.write("quarantine_cash_flows", quarantine.astype({"business_date": "datetime64[us]"}), ["raw_cash_flows"], "rows set aside for the data owner")
    ctx.save_report("cleaning_cash_flows.json", stats)


def clean_calendar(ctx: RunContext) -> None:
    store = ctx.store("clean_calendar", "svc_transform", FORECAST)
    store.write("clean_calendar", _calendar(ctx, store.read("calendar")), ["calendar"], "events expanded to one row per day; payday window added")


def clean_transactions(ctx: RunContext) -> None:
    store = ctx.store("clean_transactions", "svc_transform", FORECAST)
    df, stats = clean.clean_transactions(store.read("transactions_pseudonymised"))
    store.write("clean_transactions", df, ["transactions_pseudonymised"], "duplicates and unusable rows removed; blank channel marked unknown")
    ctx.save_report("cleaning_transactions.json", stats)


def clean_mobile_money(ctx: RunContext) -> None:
    store = ctx.store("clean_mobile_money", "svc_transform", FORECAST)
    df, stats = clean.clean_mobile_money(store.read("raw_mobile_money"), pd.Timestamp(ctx.run_date))
    store.write("clean_mobile_money", df, ["raw_mobile_money"], "text numbers parsed; missing days carried forward and flagged")
    ctx.save_report("cleaning_mobile_money.json", stats)


# 5 ---------- transformation
def build_cash_features(ctx: RunContext) -> None:
    store = ctx.store("build_cash_features", "svc_transform", FORECAST)
    df = transform.cash_features(store.read("clean_cash_flows"), ctx.params["cleaning"]["median_window_weeks"])
    store.write("feat_cash", df, ["clean_cash_flows"], "net flow, shortage-adjusted demand, lags and rolling means")


def build_behaviour_features(ctx: RunContext) -> None:
    store, k = ctx.store("build_behaviour_features", "svc_transform", FORECAST), ctx.params["privacy"]["k_threshold"]
    tx, people = store.read("clean_transactions"), store.read("customers_pseudonymised")
    people = people.merge(store.read("branches"), left_on="home_branch_id", right_on="branch_id")
    inputs = ["clean_transactions", "customers_pseudonymised", "branches"]
    store.write("feat_digital", transform.digital_share(tx, people, k), inputs, "digital share by region over the previous 28 days")
    segments = transform.segment_table(tx, people)
    kept = anonymise.suppress_small_groups(segments, "customers", k)
    marketing = ctx.store("build_behaviour_features", "svc_transform", "approved_marketing")
    marketing.write("segment_candidate", kept, inputs, f"grouped by region, area and usage; {len(segments) - len(kept)} groups under {k} customers removed")


# 6 ---------- integration
def integrate(ctx: RunContext) -> None:
    store = ctx.store("integrate", "svc_transform", FORECAST)
    parts = ["feat_cash", "clean_calendar", "clean_mobile_money", "feat_digital"]
    df = transform.integrate(*[store.read(p) for p in parts], ctx.run_id)
    store.write("cash_position_candidate", df, parts, "joined on date and region; row count unchanged")


# 7 ---------- validation of the finished table (blocking gate)
def validate_curated(ctx: RunContext) -> None:
    store = ctx.store("validate_curated", "svc_quality", "data_quality")
    sites = clean.location_table(store.read("branches"))["location_id"].tolist()
    df = gxs.with_checks(store.read("cash_position_candidate"))
    summary = gxs.run_suite(df, gxs.cash_quality_suite(sites, ctx.params["cleaning"]["balance_tolerance_ugx"], "critical")
                            + gxs.curated_extra_suite(ctx.params["quality"]["completeness_target"]), "curated_cash_position")
    ctx.save_report("validation_curated.json", summary)
    gxs.require_pass(summary)


def check_bias(ctx: RunContext) -> None:
    store = ctx.store("check_bias", "svc_fairness", "fairness_audit")
    result = run_bias_suite(store.read("fairness_demographics"), store.read("cash_position_candidate"),
                            load_yaml("bias_benchmarks.yaml"), ctx.params["fairness"])
    ctx.save_report("bias_report.json", result)


def scan_pii(ctx: RunContext) -> None:
    store, rules = ctx.store("scan_pii", "svc_privacy", "privacy_protection"), load_yaml("pii_rules.yaml")
    findings = {name: anonymise.scan_for_pii(store.read(name), rules) for name in ("cash_position_candidate", "segment_candidate")}
    ctx.save_report("pii_scan.json", findings)
    if any(findings.values()):
        raise anonymise.PrivacyError(f"Personal data found in tables awaiting publication: {findings}")


# 8 ---------- publication
def publish(ctx: RunContext) -> None:
    """Publish the cash feed. Customer segments are held back until Compliance signs off any representation flag."""
    store = ctx.store("publish", "svc_transform", FORECAST)
    fact = store.read("cash_position_candidate")
    store.write("fact_cash_position_daily", fact, ["cash_position_candidate"], "published after quality, bias and privacy checks")
    tables = {"fact_cash_position_daily": fact, "dim_location": clean.location_table(store.read("branches")),
              "dim_calendar": store.read("clean_calendar")}
    signed = {str(s["run_date"]) for s in load_yaml("bias_signoffs.yaml")["signoffs"]}
    held = ctx.load_report("bias_report.json")["representation_flagged"] and str(ctx.run_date) not in signed
    if held:
        store.path("segment_cash_behaviour").unlink(missing_ok=True)   # never leave an older table looking current
    else:
        segments = store.read("segment_candidate")
        ctx.store("publish", "svc_transform", "approved_marketing").write("segment_cash_behaviour", segments, ["segment_candidate"],
                                                                      "published after bias check or Compliance sign-off")
        tables["segment_cash_behaviour"] = segments
    build_warehouse(ROOT / ctx.params["paths"]["warehouse"], tables)
    ctx.save_report("publication.json", {"published": {k: len(v) for k, v in tables.items()},
                                         "held_for_compliance": ["segment_cash_behaviour"] if held else []})


def build_warehouse(file, tables: dict) -> None:
    temporary = file.with_suffix(".building")
    temporary.unlink(missing_ok=True)
    with duckdb.connect(str(temporary)) as db:
        for name, frame in tables.items():
            db.register("incoming", frame)
            db.execute(f"CREATE TABLE {name} AS SELECT * FROM incoming")
            db.unregister("incoming")
        db.execute((ROOT / "src/data/views.sql").read_text(encoding="utf-8"))
    temporary.replace(file)


# 9 ---------- housekeeping
def apply_retention(ctx: RunContext) -> None:
    """Delete daily files past their retention period, unless a legal hold covers the dataset."""
    store = ctx.store("apply_retention", "svc_retention", "privacy_protection")
    removed = {}
    for name, spec in store.registry.items():
        days = store.policy["zones"][spec["zone"]]["retention_days"]
        if days is None or name in store.policy["legal_holds"]:
            continue
        limit = ctx.run_date - timedelta(days=days)
        folder = store.path(name)
        if spec.get("partitioned"):
            if name == "raw_customers":     # a snapshot is still in use until a newer one arrives
                files = sorted(folder.glob("*.*"))[:-1]
            else:
                files = sorted(folder.glob("*.*"))
            old = [f for f in files if f.stem < str(limit)]
        else:
            base = folder.parent.parent     # data/interim/<run date>/<table>.parquet
            old = [f for f in base.glob(f"*/{folder.name}") if f.parent.name < str(limit)]
        for f in old:
            store.delete(name, f, reason=f"older than {days} days")
        if old:
            removed[name] = len(old)
    ctx.save_report("retention.json", {"files_deleted": removed})


def close_run(ctx: RunContext) -> None:
    """Prove the audit log is intact and write the lineage recorded during this run."""
    intact, message = ctx.audit.verify()
    events = ctx.audit.events(ctx.run_id)
    lineage = [{"output": e["dataset"], "inputs": e["inputs"], "step": e["step"], "change": e["transformation"],
                "rows": e.get("rows"), "sha256": e["sha256"]} for e in events if e["action"] == "write"]
    ctx.save_report("lineage.json", {"run_id": ctx.run_id, "run_date": ctx.run_date, "steps": lineage})
    summary = pd.DataFrame(events).groupby(["role", "action", "classification", "outcome"]).size().reset_index(name="events")
    ctx.save_report("audit_summary.json", {"log_intact": intact, "message": message, "events_this_run": len(events),
                                           "by_role": summary.to_dict("records")})
    if not intact:
        raise RuntimeError(f"Audit log check failed: {message}")


def _calendar(ctx: RunContext, raw: pd.DataFrame) -> pd.DataFrame:
    cfg, years = ctx.params["calendar"], pd.to_datetime(raw["start_date"]).dt.year
    if ctx.run_date.year not in set(years):
        raise ValueError(f"config/reference has no holiday calendar for {ctx.run_date.year}; add it before running")
    return clean.clean_calendar(raw, f"{years.min()}-01-01", ctx.run_date + timedelta(days=30), cfg["payday_start_day"], cfg["payday_end_day"])
