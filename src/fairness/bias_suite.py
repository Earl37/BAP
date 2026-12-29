"""Representation-bias checks run on every load: does the data speak for every area?

Each check yields a ratio; below the four-fifths threshold is a flag for Compliance. Flags do not
stop the load, because holding back data would not help the branches that are under-served.
"""
from __future__ import annotations

import pandas as pd

from src.governance.store import Store, load_config


def representation(shares: pd.Series, reference: pd.Series) -> pd.Series:
    """Share in our data divided by share in the reference. 1.0 is parity."""
    return (shares.reindex(reference.index).fillna(0) / reference).round(3)


def run_suite(store: Store) -> dict:
    limit = load_config("pipeline")["bias"]["ratio_threshold"]
    monthly = store.read("silver/monthly_data")
    area = monthly.drop_duplicates("Branch").set_index("Branch")["Type"]
    daily = store.read("silver/branch_cash_staged")
    tx = store.read("silver/transactions")
    checks = []

    def add(name, group, ratio, note):
        checks.append({"check": name, "group": group, "ratio": float(ratio), "flag": bool(ratio < limit),
                       "note": note})

    month = daily["date"].min().strftime("%Y-%m")
    now = monthly[monthly["Month"] == month].set_index("Branch")
    counts = now[[c for c in now if c.endswith("Txns")]].sum(axis=1)
    ref = counts.groupby(area).sum() / counts.sum()
    seen = tx["Branch"].map(area).value_counts(normalize=True)
    for g, r in representation(seen, ref).items():
        add("transaction detail vs all transactions", g, r, f"{seen.get(g, 0):.1%} of detail, {ref[g]:.1%} of network")

    branches = area.value_counts(normalize=True)
    days = daily["area_type"].value_counts(normalize=True)
    for g, r in representation(days, branches).items():
        add("daily records vs branches", g, r, f"{days[g]:.1%} of records, {branches[g]:.1%} of branches")

    ok = 1 - daily.groupby("area_type")["shortage"].mean()
    add("days without a shortage (M12 KPI)", "Upcountry / Kampala", round(ok["Upcountry"] / ok["Kampala"], 3),
        f"Upcountry {ok['Upcountry']:.1%}, Kampala {ok['Kampala']:.1%}")

    covered = int(tx["Branch"].nunique())
    flags = sum(c["flag"] for c in checks)
    store.log("BIAS_CHECK", "all", detail=f"{flags} of {len(checks)} checks flagged", status="WARN" if flags else "OK")
    return {"threshold": limit, "checks": checks, "flags": flags, "branches_with_detail": covered,
            "branches": len(area)}
