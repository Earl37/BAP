"""Bias detection suite: who is missing from the data, and does the data serve areas equally?

Part A compares the customer sample with national population shares.
Part B compares data quality and cash availability between areas.
"""
from __future__ import annotations

import pandas as pd
from scipy.stats import chisquare


def representation(sample: pd.Series, benchmark: dict, threshold: float, alpha: float) -> dict:
    """Representation ratio = a group's share of the data / its share of the population."""
    shares = benchmark["shares"]
    counts = sample.value_counts().reindex(list(shares), fill_value=0)
    n, total = int(counts.sum()), sum(shares.values())
    expected = pd.Series(shares) / total
    test = chisquare(counts, expected * n)
    groups = []
    for group, target in expected.items():
        share = counts[group] / n
        ratio = share / target
        groups.append({"group": group, "count": int(counts[group]), "sample_share": round(share, 4),
                       "benchmark_share": round(target, 4), "ratio": round(ratio, 3),
                       "under_represented": bool(ratio < threshold and test.pvalue < alpha),
                       "suggested_weight": round(1 / ratio, 3) if ratio else None})
    return {"n": n, "p_value": float(f"{test.pvalue:.3g}"), "groups": groups, "benchmark_source": benchmark["source"],
            "flagged": any(g["under_represented"] for g in groups)}


def area_parity(fact: pd.DataFrame, four_fifths: float, max_shortage_ratio: float) -> dict:
    """Rural against urban, on the three things that could disadvantage a branch in a cash model."""
    by_area = fact.groupby("area_type").agg(
        location_days=("location_id", "size"), completeness=("is_reported", "mean"),
        shortage_rate=("cash_out_flag", "mean"), demand_adjusted_rate=("is_demand_adjusted", "mean"))
    by_area["availability"] = 1 - by_area["shortage_rate"]
    rural, urban = by_area.loc["rural"], by_area.loc["urban"]
    availability = rural["availability"] / urban["availability"]
    complete = rural["completeness"] / urban["completeness"]
    shortage = rural["shortage_rate"] / urban["shortage_rate"] if urban["shortage_rate"] else float("inf")
    checks = [
        {"check": "Rural/urban cash availability ratio (M12 KPI)", "value": round(availability, 3),
         "rule": f">= {four_fifths}", "flagged": bool(availability < four_fifths)},
        {"check": "Rural/urban data completeness ratio", "value": round(complete, 3),
         "rule": f">= {four_fifths}", "flagged": bool(complete < four_fifths)},
        {"check": "Rural/urban shortage rate ratio", "value": round(shortage, 2),
         "rule": f"<= {max_shortage_ratio}", "flagged": bool(shortage > max_shortage_ratio)},
    ]
    return {"by_area": by_area.round(4).reset_index().to_dict("records"), "checks": checks}


def run_bias_suite(people: pd.DataFrame, fact: pd.DataFrame, benchmarks: dict, settings: dict) -> dict:
    result = {name: representation(people[name], spec, settings["four_fifths"], settings["chi_square_alpha"])
              for name, spec in benchmarks.items()}
    area = area_parity(fact, settings["four_fifths"], settings["max_shortage_rate_ratio"])
    return {"representation": result, "area_parity": area,
            "representation_flagged": any(r["flagged"] for r in result.values()),
            "area_flagged": any(c["flagged"] for c in area["checks"])}
