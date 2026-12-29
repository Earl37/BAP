"""Demo workbook with the same sheets as the real planning workbook, for tests and CI.

Faults are planted on purpose (duplicates, lost and negative outflows, untidy names, a missing
day, inflows that do not match the monthly sheet) so cleaning and validation have work to do.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

BRANCHES = [f"Kampala - Branch {i}" for i in range(1, 6)] + [f"Upcountry {i}" for i in range(1, 11)]
CH = {"OTC Withdrawal": 2200000, "OTC Deposit": 2800000, "ATM Withdrawal": 350000, "ATM Deposit": 900000}


def generate(cfg: dict, raw_dir: Path) -> pd.DataFrame:
    """Write the demo workbook and return the fault-free daily sheet (used only by the tests)."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(cfg["seed"])
    k = lambda x: int(round(x, -3))

    days = pd.date_range("2026-11-01", "2026-11-30")
    daily, transfers = [], []
    cash = {b: 4_000_000 * (60 if i % 3 else 300) for i, b in enumerate(BRANCHES)}
    lender = BRANCHES[0]
    cash[lender] = 60_000_000_000
    for d in days:
        lent, rows = 0, []
        for i, b in enumerate(BRANCHES):
            out, inn = k(rng.uniform(1.5e8, 3e8)), k(rng.uniform(1.4e8, 2.8e8))
            rep = k(rng.uniform(0, 8e7)) if d.day_of_week in (0, 2, 4) else 0
            opening, agent = cash[b], k(out * 0.05) if i in (6, 7) else 0
            short = max(0, out - opening - rep - k(inn * 0.4))
            if short and b != lender:
                transfers.append([d, lender, b, 100, short, "Surplus branch"])
                lent += short
            rows.append([d, b, "Demo", opening, rep, inn, out, agent, short, 0, short, 0,
                         "Shortage - borrowed" if short else "OK"])
        rows[0][9] = lent
        rows[0][12] = "Lent cash" if lent else "OK"
        for r in rows:
            r[11] = r[3] + r[4] + r[5] - r[6] + r[8] - r[9]
            cash[r[1]] = r[11]
        daily += rows
    truth = pd.DataFrame(daily, columns=[
        "Date", "Branch", "Scenario", "Opening cash (UGX)", "Replenishment (UGX)", "Inflows (UGX)", "Outflows (UGX)",
        "of which super-agent (UGX)", "Emergency cash in (UGX)", "Cash lent out (UGX)",
        "Shortfall before transfer (UGX)", "Closing cash (UGX)", "Status"])

    monthly = []
    for month in pd.period_range("2024-01", "2026-12", freq="M").astype(str):
        for i, b in enumerate(BRANCHES):
            v = [k(rng.uniform(2e9, 6e9)) for _ in CH]
            if month == "2026-11":  # the monthly sheet agrees with the daily one, except for two branches
                t = truth[truth["Branch"] == b]
                out = int((t["Outflows (UGX)"] - t["of which super-agent (UGX)"]).sum())
                inn = int(t["Inflows (UGX)"].sum() * (0.7 if i in (3, 12) else 1))
                v = [int(out * .8), int(inn * .9), out - int(out * .8), inn - int(inn * .9)]
            row = [month, int(month[:4]), b, "Kampala" if i < 5 else "Upcountry"]
            for value, ticket in zip(v, CH.values(), strict=True):
                row += [value // ticket, value]
            monthly.append(row)
    cols = ["Month", "Year", "Branch", "Type"] + [f"{c} {s}" for c in CH for s in ("Txns", "Value (UGX)")]
    monthly = pd.DataFrame(monthly, columns=cols)

    n = 3000
    channel = rng.choice(list(CH), n, p=[.26, .22, .46, .06])
    otc = pd.Series(channel).str.startswith("OTC")
    day = rng.integers(0, 30, n)
    tx = pd.DataFrame({
        "Txn ID": [f"DEMO-{i:06d}" for i in range(n)], "Date": days[day],
        "Time": [f"{h:02d}:{m:02d}:00" for h, m in zip(rng.integers(8, 20, n), rng.integers(0, 60, n), strict=True)],
        "Branch": lender, "Channel": channel, "Mode": np.where(otc, "Counter", "ATM"),
        "Type": np.where(pd.Series(channel).str.contains("Dep"), "Deposit", "Withdrawal"),
        "Account Type": rng.choice(["Individual", "Corporate"], n, p=[.9, .1]),
        "Teller / ATM ID": np.where(otc, "TLR-0" + pd.Series(rng.integers(1, 9, n)).astype(str), "ATM-DEMO-01"),
        "Amount (UGX)": rng.integers(10, 9000, n) * 1000,
        "Over UGX 20m report threshold?": "No", "Over BoU 2027 OTC cap?": "No"})

    faulty = truth.copy()
    c = "Outflows (UGX)"
    faulty[c] = faulty[c].astype(float)
    idx = rng.permutation(np.arange(20, len(faulty)))
    faulty.loc[idx[:8], c] = np.nan
    faulty.loc[idx[8:12], c] *= -1
    faulty.loc[idx[12:18], "Branch"] = " " + faulty.loc[idx[12:18], "Branch"].str.upper()
    faulty = pd.concat([faulty.drop(index=idx[18]), faulty.loc[idx[19:24]]], ignore_index=True)

    limits = pd.DataFrame([["OTC daily cap", 50000000, 500000000, "demo"],
                           ["AML large cash report threshold", 20000000, 20000000, "demo"]],
                          columns=["Rule", "Individual", "Corporate/Business", "Note"])
    moves = pd.DataFrame(transfers, columns=["Date", "From (lender)", "To (borrower)", "Distance (km, approx)",
                                             "Amount (UGX)", "Lender type"])
    with pd.ExcelWriter(raw_dir / cfg["workbook"]) as w:
        monthly.to_excel(w, sheet_name="Monthly Data", index=False)
        faulty.to_excel(w, sheet_name="Daily Cash Position", index=False)
        tx.to_excel(w, sheet_name="Individual Transactions", index=False, startrow=11)
        moves.to_excel(w, sheet_name="Interbranch Transfers", index=False)
        limits.to_excel(w, sheet_name="Regulatory Limits", index=False)
    return truth
