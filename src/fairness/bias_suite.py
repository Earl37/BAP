"""Representation-bias checks run on every load.

Each check yields a ratio against its reference; below the four-fifths threshold is a flag.
Flags go to Compliance for review. They do not stop the load, because holding back a rural
branch's data would make rural service worse.
"""
from __future__ import annotations

import pandas as pd

from src.governance.store import Store, load_config


def representation(shares: pd.Series, reference: pd.Series) -> pd.Series:
    """Share in our data divided by share in the reference population. 1.0 is parity."""
    return (shares.reindex(reference.index).fillna(0) / reference).round(3)


def run_suite(store: Store) -> dict:
    cfg = load_config("pipeline")["bias"]
    limit = cfg["ratio_threshold"]
    reg = store.read("silver/branch_register")
    area = reg.set_index("branch_id")["area_type"]
    cust = store.read("bronze/customer_transactions").drop_duplicates("customer_key")
    cust["area_type"] = cust["branch_id"].map(area)
    checks = []

    def add(name, group, ratio, note=""):
        checks.append({"check": name, "group": group, "ratio": float(ratio),
                       "flag": bool(ratio < limit), "note": note})

    ref = reg.groupby("area_type")["customers_served"].sum()
    ref = ref / ref.sum()
    seen = cust["area_type"].value_counts(normalize=True)
    for g, r in representation(seen, ref).items():
        add("customers vs register", g, r, f"{seen[g]:.1%} of extract, {ref[g]:.1%} of register")
    for col in ("gender", "age_band"):
        ref_c = pd.Series(cfg["reference"][col])
        for g, r in representation(cust[col].value_counts(normalize=True), ref_c).items():
            add(f"{col} vs reference", g, r)

    flows = store.read("silver/cash_flows")
    flows["area_type"] = flows["branch_id"].map(area)
    reported = 1 - flows["fix"].eq("imputed").groupby(flows["area_type"]).mean()
    add("feed completeness", "rural / urban", round(reported["rural"] / reported["urban"], 3),
        f"rural {reported['rural']:.1%}, urban {reported['urban']:.1%}")

    beh = store.read("silver/customer_behaviour_monthly")
    beh["area_type"] = beh["branch_id"].map(area)
    usable = 1 - beh.groupby("area_type")["is_suppressed"].mean()
    add("behaviour data usable after k-anonymity", "rural / urban", round(usable["rural"] / usable["urban"], 3),
        f"rural {usable['rural']:.1%}, urban {usable['urban']:.1%}")

    gold = store.read("silver/branch_cash_staged")
    avail = 1 - gold.groupby("area_type")["cash_out"].mean()
    add("cash availability (M12 KPI)", "rural / urban", round(avail["rural"] / avail["urban"], 3),
        f"rural {avail['rural']:.1%}, urban {avail['urban']:.1%}")

    # Mitigation for customer segmentation only: weight each area back to its true share.
    weights = (ref / seen).round(3)
    store.write(weights.rename_axis("area_type").reset_index(name="weight"), "silver/segment_weights",
                detail="reweights the customer extract to the branch register")
    flags = sum(c["flag"] for c in checks)
    store.log("BIAS_CHECK", "all", detail=f"{flags} of {len(checks)} checks flagged",
              status="WARN" if flags else "OK")
    return {"threshold": limit, "checks": checks, "flags": flags, "weights": weights.to_dict()}
