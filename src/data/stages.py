"""Pipeline stages: ingest, clean, transform, integrate. Each reads and writes through Store."""
from __future__ import annotations

import hashlib

import pandas as pd

from src.data.anonymise import CUSTOMER_PII, anonymise_transactions, suppress_small_groups
from src.governance.store import Store, load_config

CHANNELS = ["OTC Withdrawal", "OTC Deposit", "ATM Withdrawal", "ATM Deposit"]
DAILY = {"Date": "date", "Branch": "branch", "Scenario": "scenario", "Opening cash (UGX)": "opening",
         "Replenishment (UGX)": "replenishment", "Inflows (UGX)": "inflows", "Outflows (UGX)": "outflows",
         "of which super-agent (UGX)": "super_agent", "Emergency cash in (UGX)": "emergency_in",
         "Cash lent out (UGX)": "lent_out", "Shortfall before transfer (UGX)": "shortfall",
         "Closing cash (UGX)": "closing", "Status": "status"}
CONTRACT = {
    "monthly_data": {"Month", "Year", "Branch", "Type",
                     *(f"{c} {s}" for c in CHANNELS for s in ("Txns", "Value (UGX)"))},
    "daily_cash_position": set(DAILY),
    "transactions": {"Txn ID", "Date", "Time", "Branch", "Channel", "Mode", "Type", "Account Type",
                     "Teller / ATM ID", "Amount (UGX)", "Over UGX 20m report threshold?", "Over BoU 2027 OTC cap?"},
    "transfers": {"Date", "From (lender)", "To (borrower)", "Distance (km, approx)", "Amount (UGX)", "Lender type"},
    "regulatory_limits": {"Rule", "Individual", "Corporate/Business", "Note"},
}
KEY = ["branch", "date"]


# 1. Ingestion ---------------------------------------------------------------------------------
def ingest(store: Store, source: str) -> dict:
    df = store.read(f"raw/{source}")
    drift = CONTRACT[source] ^ set(df.columns)
    if source == "transactions":
        drift -= set(CUSTOMER_PII)  # allowed in, because the next step drops them
    if drift:
        store.log("CONTRACT_FAIL", f"raw/{source}", detail=f"column drift: {sorted(drift)}", status="FAILED")
        raise ValueError(f"{source}: schema drift {sorted(drift)}")
    checksum = hashlib.sha256(store.path(f"raw/{source}").read_bytes()).hexdigest()
    if source == "transactions":
        df = anonymise_transactions(df)
        store.log("ANONYMISE", source, len(df), "transaction and teller IDs keyed-hashed, time to part of day")
    if source == "regulatory_limits":
        df = df.astype({"Note": str})
    store.write(df, f"bronze/{source}", detail=f"workbook sha256 {checksum[:12]}")
    return {"rows": len(df)}


# 2. Cleaning ----------------------------------------------------------------------------------
def _tidy(names: pd.Series, register: pd.Series) -> pd.Series:
    """Match a branch name to the register whatever its case or spacing."""
    lookup = {n.strip().lower(): n for n in register}
    return names.str.strip().str.lower().map(lookup)


def clean_daily(raw: pd.DataFrame, register: pd.Series, cfg: dict) -> tuple[pd.DataFrame, dict]:
    df = raw.rename(columns=DAILY)
    m = {"rows_raw": len(df)}
    tidy = _tidy(df["branch"], register)
    m["unknown_branches"] = int(tidy.isna().sum())
    m["branch_names_fixed"] = int((tidy != df["branch"]).sum())
    df["branch"] = tidy
    df["date"] = pd.to_datetime(df["date"]).astype("datetime64[ns]")
    before = len(df)
    df = df.dropna(subset=["branch"]).drop_duplicates(KEY, keep="last")
    m["duplicates_removed"] = before - len(df)

    days = pd.DataFrame({"date": pd.date_range(df["date"].min(), df["date"].max()).astype("datetime64[ns]")})
    grid = pd.DataFrame({"branch": register}).merge(days, how="cross")
    m["rows_expected"] = len(grid)
    df = grid.merge(df, on=KEY, how="left").sort_values(KEY).reset_index(drop=True)
    absent = df["closing"].isna()
    m["missing_days"] = int(absent.sum())
    m["missing_outflows"] = int((df["outflows"].isna() & ~absent).sum())
    m["negative_outflows"] = int((df["outflows"] < 0).sum())

    # opening + replenishment + inflows + emergency - lent - outflows = closing, so one unknown can be solved.
    implied = (df["opening"] + df["replenishment"] + df["inflows"] + df["emergency_in"] - df["lent_out"]
               - df["closing"])
    bad = ~absent & (df["outflows"].isna() | (df["outflows"] < 0))
    df["fix"] = "none"
    df.loc[bad, "outflows"] = implied[bad]
    df.loc[bad, "fix"] = "recovered"

    wk = [df["branch"], df["date"].dt.day_of_week]
    for c in ("inflows", "outflows"):
        prior = df[c].groupby(wk).transform(
            lambda s: s.shift().rolling(cfg["impute_weeks"], min_periods=1).median())
        df[c] = df[c].fillna(prior).fillna(df[c].groupby(df["branch"]).transform("median"))
    g = df.groupby("branch")
    df["closing"] = df["closing"].fillna(g["opening"].shift(-1)).fillna(g["closing"].ffill())
    df["opening"] = df["opening"].fillna(g["closing"].shift()).fillna(df["closing"])
    flows = ["replenishment", "super_agent", "emergency_in", "lent_out", "shortfall"]
    df[flows] = df[flows].fillna(0)
    df["scenario"] = g["scenario"].transform(lambda s: s.ffill().bfill())
    df["status"] = df["status"].fillna("Missing")
    df.loc[absent, "fix"] = "estimated"

    residual = (df["opening"] + df["replenishment"] + df["inflows"] + df["emergency_in"] - df["lent_out"]
                - df["outflows"] - df["closing"])[~absent].abs()
    m["balance_breaks"] = int((residual > cfg["balance_tolerance"]).sum())
    m["balance_rounding"] = int(residual.between(1, cfg["balance_tolerance"]).sum())
    m["opening_breaks"] = int(((df["opening"] - g["closing"].shift()).abs() > 1)[~absent].sum())
    m["recovered_exactly"], m["estimated"] = int(bad.sum()), int(absent.sum())
    m["completeness"] = round(1 - m["estimated"] / len(df), 4)
    return df, m


def clean(store: Store) -> dict:
    cfg = load_config("pipeline")
    monthly = store.read("bronze/monthly_data")
    register = monthly["Branch"].drop_duplicates()
    m = {"monthly_duplicates": int(monthly.duplicated(["Month", "Branch"]).sum()),
         "monthly_missing_values": int(monthly.isna().sum().sum())}
    store.write(monthly.drop_duplicates(["Month", "Branch"]), "silver/monthly_data")

    daily, stats = clean_daily(store.read("bronze/daily_cash_position"), register, cfg["cleaning"])
    m |= stats
    store.write(daily, "silver/daily_cash_position",
                detail=f"{m['recovered_exactly']} recovered, {m['estimated']} estimated")

    tx = store.read("bronze/transactions")
    m["transaction_duplicates"] = int(tx.duplicated("Txn ID").sum())
    m["transaction_missing_values"] = int(tx.isna().sum().sum())
    store.write(tx.drop_duplicates("Txn ID"), "silver/transactions")
    store.write(store.read("bronze/transfers"), "silver/transfers")
    store.write(store.read("bronze/regulatory_limits"), "silver/regulatory_limits")
    return m


# 3. Transformation ----------------------------------------------------------------------------
def transform(store: Store) -> dict:
    cfg = load_config("pipeline")
    d = store.read("silver/daily_cash_position")
    d["net_outflow"] = d["outflows"] - d["inflows"]
    d["shortage"] = d["status"].str.startswith("Shortage")
    d["is_estimated"] = d["fix"].eq("estimated")
    d["day_of_week"] = d["date"].dt.day_of_week
    g = d.groupby("branch")["outflows"]
    d["outflow_lag7"] = g.shift(7)  # blank for the first week: there is no history yet
    d["days_of_cover"] = d["closing"] / g.transform("mean")
    store.write(d, "silver/branch_day_features")

    tx = store.read("silver/transactions")
    grp = tx.groupby(["Branch", "Date", "Channel", "Account Type"], as_index=False).agg(
        n_transactions=("Amount (UGX)", "size"), value=("Amount (UGX)", "sum"))
    grp = suppress_small_groups(grp, "n_transactions", ["value"], cfg["privacy"]["min_group_size"])
    hidden = int(grp["is_suppressed"].sum())
    store.write(grp, "silver/transaction_groups", detail=f"{hidden} small groups hidden")

    t = store.read("silver/transfers")
    inn = t.groupby(["To (borrower)", "Date"], as_index=False).agg(
        transfers_in=("Amount (UGX)", "sum"), n_transfers=("Amount (UGX)", "size"),
        avg_distance_km=("Distance (km, approx)", "mean")).rename(columns={"To (borrower)": "branch", "Date": "date"})
    store.write(inn, "silver/transfers_in")
    return {"branch_days": len(d), "transaction_groups": len(grp), "suppressed": hidden,
            "borrower_days": len(inn)}


# 4. Integration -------------------------------------------------------------------------------
def integrate(store: Store) -> dict:
    limit = load_config("pipeline")["reconciliation"]["max_gap_pct"]
    d = store.read("silver/branch_day_features")
    n = len(d)
    monthly = store.read("silver/monthly_data")
    v = {c: f"{c} Value (UGX)" for c in CHANNELS}
    month = d["date"].min().strftime("%Y-%m")
    now = monthly[monthly["Month"] == month].set_index("Branch")

    # Does the daily sheet add up to the monthly sheet? Super-agent cash is extra by design, so leave it out.
    s = d.groupby("branch")[["inflows", "outflows", "super_agent"]].sum()
    rec = pd.DataFrame({
        "monthly_in": now[v["OTC Deposit"]] + now[v["ATM Deposit"]],
        "monthly_out": now[v["OTC Withdrawal"]] + now[v["ATM Withdrawal"]]}).join(s)
    rec["inflow_gap"] = rec["inflows"] - rec["monthly_in"]
    rec["outflow_gap"] = rec["outflows"] - rec["super_agent"] - rec["monthly_out"]
    rec["inflow_gap_pct"] = 100 * rec["inflow_gap"] / rec["monthly_in"]
    rec["outflow_gap_pct"] = 100 * rec["outflow_gap"] / rec["monthly_out"]
    by = d.groupby("branch")
    rec["shortage_rate"] = by["shortage"].mean()
    rec["shortage_days"] = by["shortage"].sum()
    rec["avg_days_of_cover"] = by["days_of_cover"].mean()
    rec["completeness"] = 1 - by["is_estimated"].mean()
    rec["area_type"] = now["Type"]
    rec["inflow_unreconciled"] = rec["inflow_gap_pct"].abs() > limit
    rec = rec.rename_axis("branch").reset_index()
    store.write(rec, "silver/branch_reconciliation",
                detail=f"{int(rec['inflow_unreconciled'].sum())} branches outside {limit}%")

    d = d.merge(rec[["branch", "area_type", "inflow_unreconciled"]], on="branch", how="left", validate="m:1")
    t = store.read("silver/transfers_in")
    t["date"] = t["date"].astype("datetime64[ns]")
    d = d.merge(t, on=KEY, how="left", validate="1:1")
    d[["transfers_in", "n_transfers"]] = d[["transfers_in", "n_transfers"]].fillna(0)
    if len(d) != n:
        raise ValueError("join changed the row count")
    transfer_gap = float((d["transfers_in"] - d["emergency_in"]).abs().max())
    store.write(d, "silver/branch_cash_staged", detail="held in staging until validation passes")

    out = monthly[v["OTC Withdrawal"]] + monthly[v["ATM Withdrawal"]]
    inn = monthly[v["OTC Deposit"]] + monthly[v["ATM Deposit"]]
    month_table = monthly.assign(total_outflow=out, total_inflow=inn, net_flow=inn - out)
    store.write(month_table, "silver/branch_month_staged")
    return {"rows": len(d), "monthly_rows": len(month_table), "columns": d.shape[1],
            "max_transfer_gap": transfer_gap,
            "total_outflow_bn": round(out.sum() / 1e9, 1), "total_inflow_bn": round(inn.sum() / 1e9, 1),
            "unreconciled": rec.loc[rec["inflow_unreconciled"], ["branch", "inflow_gap", "inflow_gap_pct"]]
            .round(2).to_dict("records"),
            "max_outflow_gap_pct": round(float(rec["outflow_gap_pct"].abs().max()), 2)}
