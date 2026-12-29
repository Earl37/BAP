"""Pipeline stages: ingest, clean, transform, integrate. Each reads and writes through Store."""
from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd

from src.data.anonymise import anonymise_transactions, suppress_small_groups
from src.governance.store import Store, load_config

CONTRACT = {
    "cash_flows": {"date", "branch_id", "point_type", "deposits", "withdrawals", "replenishment",
                   "closing_balance"},
    "calendar": {"date", "is_public_holiday", "is_festival", "is_payday", "is_school_fees"},
    "customer_transactions": {"txn_id", "customer_id", "full_name", "phone", "national_id", "account_no",
                              "date_of_birth", "gender", "branch_id", "txn_ts", "channel", "amount",
                              "narration"},
    "mobile_money": {"date", "branch_id", "mm_cash_in", "mm_cash_out"},
    "branch_register": {"branch_id", "region", "area_type", "customers_served"},
}
FLOW_KEY = ["branch_id", "point_type", "date"]


# 1. Ingestion ---------------------------------------------------------------------------------
def ingest(store: Store, source: str) -> dict:
    df = store.read(f"raw/{source}")
    drift = CONTRACT[source] ^ set(df.columns)
    if drift:
        store.log("CONTRACT_FAIL", f"raw/{source}", detail=f"column drift: {sorted(drift)}", status="FAILED")
        raise ValueError(f"{source}: schema drift {sorted(drift)}")
    checksum = hashlib.sha256(store.path(f"raw/{source}").read_bytes()).hexdigest()
    if source == "customer_transactions":
        df = anonymise_transactions(df)
        store.log("ANONYMISE", source, len(df), "4 identifiers dropped, ID keyed-hashed, DOB to age band")
    store.write(df, f"bronze/{source}", detail=f"source sha256 {checksum[:12]}")
    return {"rows": len(df)}


# 2. Cleaning ----------------------------------------------------------------------------------
def _dates(s: pd.Series) -> pd.Series:
    iso = pd.to_datetime(s, format="%Y-%m-%d", errors="coerce")
    return iso.fillna(pd.to_datetime(s, format="%d/%m/%Y", errors="coerce")).astype("datetime64[ns]")


def clean_flows(raw: pd.DataFrame, calendar: pd.DataFrame, cfg: dict) -> tuple[pd.DataFrame, dict]:
    m = {"rows_raw": len(raw)}
    df = raw.copy()
    m["date_formats_fixed"] = int(df["date"].str.contains("/").sum())
    df["date"] = _dates(df["date"])
    tidy = df["branch_id"].str.strip().str.upper().str.replace("_", "-")
    m["branch_codes_fixed"] = int((tidy != df["branch_id"]).sum())
    df["branch_id"] = tidy

    before = len(df)
    df = df.drop_duplicates(FLOW_KEY, keep="last")
    m["duplicates_removed"] = before - len(df)

    # Every open cash point should report every day (branches close on Sundays).
    days = pd.to_datetime(calendar["date"]).astype("datetime64[ns]")
    grid = df[["branch_id", "point_type"]].drop_duplicates().merge(pd.DataFrame({"date": days}), how="cross")
    grid = grid[~((grid["point_type"] == "BRANCH") & (grid["date"].dt.day_of_week == 6))]
    m["rows_expected"] = len(grid)
    df = grid.merge(df, on=FLOW_KEY, how="left").sort_values(FLOW_KEY).reset_index(drop=True)
    absent = df["closing_balance"].isna()
    m["missing_days"] = int(absent.sum())

    g = df.groupby(["branch_id", "point_type"])
    m["missing_withdrawals"] = int((df["withdrawals"].isna() & ~absent).sum())
    m["negative_withdrawals"] = int((df["withdrawals"] < 0).sum())
    typical = df["withdrawals"].abs().groupby([df["branch_id"], df["point_type"],
                                               df["date"].dt.day_of_week]).transform("median")
    implied = g["closing_balance"].shift() + df["deposits"] + df["replenishment"] - df["closing_balance"]
    off = (df["withdrawals"] - implied).abs() > cfg["identity_tolerance"]
    keyed = (df["withdrawals"] > cfg["outlier_multiple"] * typical) & (off | implied.isna())
    m["keying_errors"] = int(keyed.sum())
    bad = keyed | (df["withdrawals"] < 0) | (df["withdrawals"].isna() & ~absent)
    m["complete_before"] = round(1 - (absent | bad).sum() / len(df), 4)

    # First choice: rebuild the exact value from the balance identity. Second: weekday median.
    df["fix"] = "none"
    exact = bad & implied.notna() & (implied >= 0)
    df.loc[exact, "withdrawals"] = implied[exact]
    df.loc[exact, "fix"] = "recovered"
    todo = (bad & ~exact) | absent
    df.loc[todo, "withdrawals"] = np.nan
    wk = [df["branch_id"], df["point_type"], df["date"].dt.day_of_week]
    for col in ("withdrawals", "deposits"):
        prior = df[col].groupby(wk).transform(
            lambda s: s.shift().rolling(cfg["impute_weeks"], min_periods=1).median())
        overall = df[col].groupby(wk).transform("median")
        df[col] = df[col].fillna(prior).fillna(overall).round()
    df.loc[todo, "fix"] = "imputed"
    df["replenishment"] = df["replenishment"].fillna(0)
    df["closing_balance"] = g["closing_balance"].ffill().fillna(g["closing_balance"].bfill())
    m["recovered_exactly"] = int(exact.sum())
    m["imputed"] = int(todo.sum())
    m["rows_clean"] = len(df)
    # Traceable = reported or exactly rebuilt; the rest are estimates and stay flagged.
    m["complete_after_recovery"] = round(1 - todo.sum() / len(df), 4)
    return df, m


def clean(store: Store) -> dict:
    cfg = load_config("pipeline")["cleaning"]
    cal = store.read("bronze/calendar")
    flows, m = clean_flows(store.read("bronze/cash_flows"), cal, cfg)
    store.write(flows, "silver/cash_flows", detail=f"{m['recovered_exactly']} recovered, {m['imputed']} imputed")
    cal["date"] = pd.to_datetime(cal["date"]).astype("datetime64[ns]")
    store.write(cal, "silver/calendar")
    mm = store.read("bronze/mobile_money")
    mm["date"] = _dates(mm["date"])
    store.write(mm.drop_duplicates(["branch_id", "date"]), "silver/mobile_money")
    store.write(store.read("bronze/branch_register"), "silver/branch_register")
    return m


# 3. Transformation ----------------------------------------------------------------------------
def transform(store: Store) -> dict:
    cfg = load_config("pipeline")
    f = store.read("silver/cash_flows")
    f["cash_out"] = f["closing_balance"].le(0) & f["fix"].ne("imputed")
    f["estimated"] = f["fix"].eq("imputed")
    d = f.groupby(["branch_id", "date"], as_index=False).agg(
        deposits=("deposits", "sum"), withdrawals=("withdrawals", "sum"),
        replenishment=("replenishment", "sum"), closing_balance=("closing_balance", "sum"),
        cash_out=("cash_out", "max"), is_estimated=("estimated", "max"))
    d = d.sort_values(["branch_id", "date"])
    d["net_demand"] = d["withdrawals"] - d["deposits"]
    g = d.groupby("branch_id")["net_demand"]
    d["net_demand_lag7"] = g.shift(7)
    d["net_demand_avg28"] = g.transform(lambda s: s.shift(1).rolling(28).mean())  # past days only
    d["day_of_week"] = d["date"].dt.day_of_week
    store.write(d, "silver/branch_day_features")

    t = store.read("bronze/customer_transactions")
    t["month"] = t["date"].dt.to_period("M").dt.to_timestamp().astype("datetime64[ns]")
    t["digital"] = t["channel"].isin(["MOBILE", "CARD"])
    b = t.groupby(["branch_id", "month"], as_index=False).agg(
        n_customers=("customer_key", "nunique"), digital_share=("digital", "mean"),
        avg_ticket=("amount", "mean"))
    b = suppress_small_groups(b, "n_customers", ["digital_share", "avg_ticket"],
                              cfg["privacy"]["min_group_size"])
    store.write(b, "silver/customer_behaviour_monthly", detail=f"{int(b['is_suppressed'].sum())} small groups hidden")
    return {"rows": len(d), "behaviour_rows": len(b), "suppressed": int(b["is_suppressed"].sum())}


# 4. Integration -------------------------------------------------------------------------------
def integrate(store: Store) -> dict:
    d = store.read("silver/branch_day_features")
    n = len(d)
    reg = store.read("silver/branch_register")[["branch_id", "region", "area_type"]]
    d = d.merge(reg, on="branch_id", how="left", validate="m:1")
    d = d.merge(store.read("silver/calendar"), on="date", how="left", validate="m:1")
    d = d.merge(store.read("silver/mobile_money"), on=["branch_id", "date"], how="left", validate="1:1")
    d = d.sort_values(["branch_id", "date"])
    for c in ("mm_cash_in", "mm_cash_out"):
        d[c] = d.groupby("branch_id")[c].ffill()

    # Behaviour is joined one month late, so a forecast never sees the month it predicts.
    b = store.read("silver/customer_behaviour_monthly")[["branch_id", "month", "digital_share"]]
    b["month"] = (b["month"] + pd.DateOffset(months=1)).astype("datetime64[ns]")
    d["month"] = d["date"].dt.to_period("M").dt.to_timestamp().astype("datetime64[ns]")
    d = d.merge(b, on=["branch_id", "month"], how="left", validate="m:1")
    d["digital_share_filled"] = d["digital_share"].isna()
    peer = d.groupby(["area_type", "month"])["digital_share"].transform("median")
    d["digital_share"] = d["digital_share"].fillna(peer)
    if len(d) != n:
        raise ValueError("join changed the row count")

    warm = d["date"] < d["date"].min() + pd.DateOffset(months=1)  # no lag or behaviour history yet
    d = d[~warm].dropna(subset=["mm_cash_in", "mm_cash_out"]).drop(columns="month").reset_index(drop=True)
    store.write(d, "silver/branch_cash_staged", detail="held in staging until validation passes")
    return {"rows": len(d), "warm_up_dropped": int(n - len(d)), "columns": d.shape[1]}
