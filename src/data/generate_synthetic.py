"""Synthetic stand-in for the four M12 data sources plus the branch register.

No real bank or customer data. Defects are planted on purpose (duplicates, gaps, sign and
keying errors, mixed formats, weaker rural coverage) so that cleaning, validation and the
bias suite have something to find.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

FIRST = ["Amina", "Brian", "Carol", "David", "Esther", "Farid", "Grace", "Hassan", "Irene", "Joel"]
LAST = ["Abara", "Bello", "Chanda", "Diallo", "Eze", "Fofana", "Gondwe", "Hamisi", "Issa", "Juma"]


def make_branches(cfg, rng):
    rows, n = [], 0
    regions = ["North", "East", "South", "West", "Central"]
    size = {"urban": 1.0, "semi_urban": 0.6, "rural": 0.35}
    served = {"urban": (9000, 14000), "semi_urban": (6000, 9000), "rural": (6500, 9500)}
    for area, count in cfg["branches"].items():
        for _ in range(count):
            n += 1
            rows.append({"branch_id": f"BR-{n:03d}", "region": regions[n % 5], "area_type": area,
                         "customers_served": int(rng.integers(*served[area])),
                         "scale": round(size[area] * rng.uniform(0.8, 1.25), 3)})
    return pd.DataFrame(rows)


def make_calendar(cfg):
    days = pd.date_range(cfg["history"]["start"], cfg["history"]["end"])
    c = pd.DataFrame({"date": days})
    md = days.strftime("%m-%d")
    c["is_public_holiday"] = md.isin(["01-01", "05-01", "12-25", "12-26"])
    c["is_festival"] = md.isin([f"12-{d}" for d in range(18, 25)])
    c["is_payday"] = (days.day >= 25) & (days.day <= 28)
    c["is_school_fees"] = days.month.isin([2, 5, 9]) & (days.day <= 10)
    c["date"] = days.strftime("%Y-%m-%d")
    return c


def make_cash_flows(branches, calendar, rng):
    """True (defect-free) daily flows; closing = opening + deposits + replenishment - withdrawals."""
    days = pd.to_datetime(calendar["date"])
    n = len(days)
    dow = days.dt.day_of_week.to_numpy()
    lift = (1 + 0.55 * calendar["is_payday"] + 0.70 * calendar["is_festival"]
            + 0.35 * calendar["is_school_fees"]).to_numpy()
    digital_shift = np.linspace(1.0, 0.80, n)  # cash use falls as mobile payments grow
    weekday = np.array([1.15, 1.0, 0.95, 1.0, 1.25, 0.8, 0.5])[dow]
    out = []
    for b in branches.itertuples():
        for point, base in (("BRANCH", 60000), ("ATM", 35000)):
            base = base * b.scale
            wd = base * weekday * lift * digital_shift * rng.lognormal(0, 0.16, n)
            dep = 0.72 * base * weekday * digital_shift * rng.lognormal(0, 0.16, n)
            if point == "ATM":
                dep = dep * 0.35
            # Rural points are visited less often by cash-in-transit and hold a thinner buffer.
            gap = {"urban": 2, "semi_urban": 3, "rural": 7}[b.area_type]
            target = base * {"urban": 4.2, "semi_urban": 4.6, "rural": 7.4}[b.area_type]
            bal, off = target, int(rng.integers(0, gap))
            for i in range(n):
                if point == "BRANCH" and dow[i] == 6:
                    continue
                rep = max(0.0, target - bal) if (i + off) % gap == 0 else 0.0
                avail = bal + rep + dep[i]
                w = min(wd[i], avail)
                rep, d, w = round(rep), round(dep[i]), int(w)
                new = max(0, round(bal) + rep + d - w)
                w = round(bal) + rep + d - new
                bal = new
                out.append((calendar["date"].iat[i], b.branch_id, point, float(d), float(w),
                            float(rep), float(new)))
    return pd.DataFrame(out, columns=["date", "branch_id", "point_type", "deposits", "withdrawals",
                                      "replenishment", "closing_balance"])


def add_defects(flows, branches, rng):
    df = flows.merge(branches[["branch_id", "area_type"]], on="branch_id")
    # Late or lost feeds: far more common where connectivity is weak.
    p = df["area_type"].map({"urban": 0.004, "semi_urban": 0.012, "rural": 0.06})
    df = df[rng.random(len(df)) >= p].drop(columns="area_type").reset_index(drop=True)
    idx = rng.permutation(len(df))
    a, b, c = (int(len(df) * f) for f in (0.012, 0.004, 0.003))
    df.loc[idx[:a], "withdrawals"] = np.nan
    df.loc[idx[a:a + b], "withdrawals"] *= -1
    df.loc[idx[a + b:a + b + c], "withdrawals"] *= 100
    df = pd.concat([df, df.sample(frac=0.015, random_state=int(rng.integers(1e6)))], ignore_index=True)
    messy = rng.random(len(df)) < 0.03
    df.loc[messy, "branch_id"] = " " + df.loc[messy, "branch_id"].str.lower().str.replace("-", "_")
    alt = rng.random(len(df)) < 0.05
    df.loc[alt, "date"] = pd.to_datetime(df.loc[alt, "date"]).dt.strftime("%d/%m/%Y")
    return df


def make_customers(cfg, branches, calendar, rng):
    n = cfg["customers_extract"]
    # The extract over-samples urban customers relative to the branch register.
    w = branches["customers_served"] * branches["area_type"].map(
        {"urban": 1.15, "semi_urban": 1.0, "rural": 0.62})
    home = rng.choice(branches["branch_id"], n, p=(w / w.sum()).to_numpy())
    cust = pd.DataFrame({
        "customer_id": [f"C{100000 + i}" for i in range(n)],
        "full_name": [f"{rng.choice(FIRST)} {rng.choice(LAST)}" for _ in range(n)],
        "phone": [f"+000 7{rng.integers(10, 99)} {rng.integers(100000, 999999)}" for _ in range(n)],
        "national_id": [f"SYN{rng.integers(10**8, 10**9)}" for _ in range(n)],
        "account_no": [f"000{rng.integers(10**9, 10**10)}" for _ in range(n)],
        "date_of_birth": pd.to_datetime("2025-12-31") - pd.to_timedelta(
            (rng.choice([18, 30, 45, 60], n, p=[.33, .38, .20, .09]) * 365.25
             + rng.uniform(0, 12 * 365, n)).astype(int), unit="D"),
        "gender": rng.choice(["F", "M"], n, p=[0.44, 0.56]),
        "branch_id": home,
    })
    m = cfg["transactions_extract"]
    who = rng.integers(0, n, m)
    day = rng.integers(0, len(calendar), m)
    p_digital = 0.30 + 0.25 * day / len(calendar)
    digital = rng.random(m) < p_digital
    channel = np.where(digital, rng.choice(["MOBILE", "CARD"], m, p=[.8, .2]),
                       rng.choice(["TELLER", "ATM"], m, p=[.45, .55]))
    t = cust.iloc[who].reset_index(drop=True)
    t.insert(0, "txn_id", [f"T{i:07d}" for i in range(m)])
    t["txn_ts"] = (pd.to_datetime(calendar["date"].iloc[day]).reset_index(drop=True)
                   + pd.to_timedelta(rng.integers(8 * 3600, 18 * 3600, m), unit="s"))
    t["channel"] = channel
    t["amount"] = rng.lognormal(4.6, 0.8, m).round(2)
    t["narration"] = np.where(rng.random(m) < 0.1, "Sent to " + t["phone"], "Payment")
    return t


def make_mobile_money(branches, calendar, rng):
    n = len(calendar)
    frames = []
    for b in branches.itertuples():
        trend = np.linspace(0.7, 1.4, n) * b.scale
        f = pd.DataFrame({"date": calendar["date"], "branch_id": b.branch_id,
                          "mm_cash_in": (22000 * trend * rng.lognormal(0, .12, n)).round(),
                          "mm_cash_out": (25000 * trend * rng.lognormal(0, .12, n)).round()})
        frames.append(f[rng.random(n) >= 0.01])
    return pd.concat(frames, ignore_index=True)


def generate(cfg: dict, raw_dir: Path) -> pd.DataFrame:
    """Write the raw files and return the defect-free flows (used only by the tests)."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(cfg["seed"])
    branches, calendar = make_branches(cfg, rng), make_calendar(cfg)
    truth = make_cash_flows(branches, calendar, rng)
    add_defects(truth, branches, rng).to_csv(raw_dir / "cash_flows.csv", index=False)
    make_customers(cfg, branches, calendar, rng).to_csv(raw_dir / "customer_transactions.csv", index=False)
    make_mobile_money(branches, calendar, rng).to_json(raw_dir / "mobile_money.jsonl",
                                                       orient="records", lines=True)
    branches.drop(columns="scale").to_csv(raw_dir / "branch_register.csv", index=False)
    (raw_dir / "calendar.json").write_text(json.dumps(calendar.to_dict("records")))
    return truth
