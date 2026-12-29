"""Create SYNTHETIC source files with realistic faults, so the pipeline can be run and
tested without bank data. Every person, balance and shortage here is invented.
Only the branch towns and the 2026 holiday calendar come from outside.

Run: python -m src.data.generate_sample
"""
from __future__ import annotations

import json
import shutil

import numpy as np
import pandas as pd

from src.data.store import ROOT, load_yaml

LEVEL = {"urban": 340e6, "semi-urban": 190e6, "rural": 120e6}       # daily branch withdrawals, UGX
RESUPPLY_DELAY = {"urban": 0.04, "semi-urban": 0.12, "rural": 0.30}  # chance a CIT delivery slips a day
FIRST = ["Amina", "Brian", "Carol", "David", "Esther", "Fred", "Grace", "Henry", "Irene", "Joel"]
LAST = ["Okello", "Namuli", "Mugisha", "Atim", "Kato", "Nakato", "Opio", "Auma", "Byaruhanga", "Wasswa"]


def day_flags(days: pd.DatetimeIndex, calendar: pd.DataFrame) -> pd.DataFrame:
    flags = pd.DataFrame(index=days)
    flags["holiday"] = flags["fees"] = False
    for row in calendar.itertuples():
        column = "fees" if row.event_type == "school_fees" else "holiday"
        flags.loc[row.start_date:row.end_date, column] = True
    flags["payday"] = (days.day >= 25) | (days.day <= 2)
    flags["eve"] = flags["holiday"].shift(-1, fill_value=False)
    return flags


def simulate_cash(branches: pd.DataFrame, flags: pd.DataFrame, rng) -> pd.DataFrame:
    rows = []
    for b in branches.itertuples():
        sites = [(b.branch_id, "BRANCH", LEVEL[b.area_type])]
        sites += [(f"{b.branch_id}-ATM{k}", "ATM", LEVEL[b.area_type] * 0.18) for k in range(1, b.atm_count + 1)]
        for location, kind, level in sites:
            level *= rng.uniform(0.85, 1.15)
            balance, target = level * 3.0, level * 3.6
            for i, (day, f) in enumerate(flags.iterrows()):
                if kind == "BRANCH" and (day.day_of_week == 6 or f.holiday):
                    continue
                weekday = [1.15, 1.0, 0.95, 0.95, 1.15, 0.7, 0.6][day.day_of_week]
                lift = 1 + 0.35 * f.payday + 0.45 * f.eve + 0.25 * f.fees
                digital = 1 - 0.15 * i / len(flags)      # cash use drifts down as customers go digital
                demand = level * weekday * lift * digital * rng.lognormal(0, 0.16)
                deposits = level * weekday * digital * 0.78 * rng.lognormal(0, 0.15) if kind == "BRANCH" else 0.0
                delivery = 0.0
                if balance < level * 1.5 and rng.random() > RESUPPLY_DELAY[b.area_type]:
                    delivery = target - balance
                opening, deposits, delivery = round(balance, -3), round(deposits, -3), round(delivery, -3)
                available = opening + deposits + delivery
                paid = min(round(demand, -3), available)
                balance = available - paid
                rows.append((location, kind, day, opening, deposits, paid, delivery, balance, int(demand > available)))
    return pd.DataFrame(rows, columns=["location_id", "location_type", "business_date", "opening_balance_ugx",
                                       "deposits_ugx", "withdrawals_ugx", "replenishment_ugx",
                                       "closing_balance_ugx", "cash_out_flag"])


def add_faults(cash: pd.DataFrame, branches: pd.DataFrame, rng) -> pd.DataFrame:
    """Plant the data quality problems the cleaning step has to find."""
    area = cash["location_id"].str[:5].map(branches.set_index("branch_id")["area_type"])
    risk = area.map({"urban": 0.5, "semi-urban": 1.0, "rural": 2.6})
    cash = cash[rng.random(len(cash)) > 0.006 * risk].reset_index(drop=True)          # returns never sent
    risk = cash["location_id"].str[:5].map(branches.set_index("branch_id")["area_type"]).map(
        {"urban": 0.5, "semi-urban": 1.0, "rural": 2.6})
    money = ["withdrawals_ugx", "deposits_ugx", "closing_balance_ugx"]
    for column in money:
        cash.loc[rng.random(len(cash)) < 0.006 * risk, column] = np.nan               # blank fields
    pick = rng.random(len(cash))
    cash.loc[pick < 0.004, "withdrawals_ugx"] /= 1000                                 # typed in thousands
    cash.loc[(pick >= 0.004) & (pick < 0.008), "withdrawals_ugx"] *= -1               # wrong sign
    arrival = cash["business_date"] + pd.to_timedelta((rng.random(len(cash)) < 0.02) * 2, unit="D")
    cash["extracted_at"] = arrival + pd.Timedelta(hours=21)
    cash["arrival"] = arrival
    dates = cash["business_date"]
    cash["business_date"] = np.where(cash["location_id"].str.startswith("BR007"),     # one branch uses d/m/Y
                                     dates.dt.strftime("%d/%m/%Y"), dates.dt.strftime("%Y-%m-%d"))
    messy = rng.random(len(cash)) < 0.01
    cash.loc[messy, "location_id"] = " " + cash.loc[messy, "location_id"].str.lower()
    copies = cash.sample(frac=0.012, random_state=1).assign(
        extracted_at=lambda d: d["extracted_at"] + pd.Timedelta(minutes=40))           # sent twice
    ghost = cash.sample(6, random_state=2).assign(location_id="BR099")                  # unknown branch
    return pd.concat([cash, copies, ghost], ignore_index=True)


def make_customers(branches: pd.DataFrame, n: int, rng) -> pd.DataFrame:
    # Women, over-60s and the Northern region are under-represented on purpose.
    region_share = {"Central": 0.42, "Eastern": 0.21, "Northern": 0.13, "Western": 0.24}
    weight = branches["region"].map(region_share) / branches.groupby("region")["branch_id"].transform("count")
    band = rng.choice(3, n, p=[0.50, 0.45, 0.05])
    age = np.select([band == 0, band == 1], [rng.integers(19, 30, n), rng.integers(32, 59, n)], rng.integers(62, 85, n))
    names = [f"{rng.choice(FIRST)} {rng.choice(LAST)}" for _ in range(n)]
    gender = rng.choice(["F", "M"], n, p=[0.37, 0.63])
    born = pd.Timestamp("2026-06-30") - pd.to_timedelta(age * 365.25, unit="D")
    return pd.DataFrame({
        "customer_id": [f"C{100000 + i}" for i in range(n)],
        "full_name": names,
        "national_id": [f"C{g}{i:012d}" for i, g in zip(range(n), gender, strict=True)],
        "phone": [f"+25670{i:07d}" for i in range(n)],
        "email": [f"{name.lower().replace(' ', '.')}{i}@example.com" for i, name in enumerate(names)],
        "home_address": [f"Plot {i % 90 + 1}, Example Road" for i in range(n)],
        "date_of_birth": pd.Series(born).dt.strftime("%Y-%m-%d"),
        "gender": gender,
        "home_branch_id": rng.choice(branches["branch_id"], n, p=weight / weight.sum()),
        "opened_on": (pd.Timestamp("2025-12-31") - pd.to_timedelta(rng.integers(30, 4000, n), unit="D")).strftime("%Y-%m-%d"),
    })


def make_transactions(customers: pd.DataFrame, branches: pd.DataFrame, days: pd.DatetimeIndex, rng) -> pd.DataFrame:
    n = len(customers) * 16
    who = rng.integers(0, len(customers), n)
    when = rng.integers(0, len(days), n)
    area = customers["home_branch_id"].map(branches.set_index("branch_id")["area_type"]).to_numpy()[who]
    leaning = rng.beta(2, 2, len(customers))[who] * 0.4
    digital = pd.Series(area).map({"urban": 0.40, "semi-urban": 0.27, "rural": 0.17}).to_numpy() + leaning + 0.12 * when / len(days)
    is_digital = rng.random(n) < digital
    channel = np.where(is_digital, rng.choice(["mobile_app", "mobile_money", "card"], n, p=[0.35, 0.5, 0.15]),
                       rng.choice(["teller", "atm"], n, p=[0.55, 0.45]))
    tx = pd.DataFrame({
        "transaction_id": [f"T{i:08d}" for i in range(n)],
        "customer_id": customers["customer_id"].to_numpy()[who],
        "account_no": [f"9030{w:08d}" for w in who],
        "counterparty_phone": np.where(channel == "mobile_money", [f"+25677{i % 10**7:07d}" for i in range(n)], ""),
        "narration": [f"Payment to {rng.choice(FIRST)} 0772{i % 10**6:06d}" if i % 9 == 0 else "Cash" for i in range(n)],
        "txn_timestamp": (days[when] + pd.to_timedelta(rng.integers(8 * 3600, 18 * 3600, n), unit="s")).strftime("%Y-%m-%d %H:%M:%S"),
        "channel": channel,
        "direction": rng.choice(["withdrawal", "deposit"], n, p=[0.6, 0.4]),
        "amount_ugx": np.round(rng.lognormal(12.0, 0.9, n), -2),
    })
    tx.loc[rng.random(n) < 0.006, "channel"] = np.nan
    tx.loc[rng.random(n) < 0.004, "amount_ugx"] = np.nan
    return pd.concat([tx, tx.sample(frac=0.008, random_state=3)], ignore_index=True)


def make_mobile_money(days: pd.DatetimeIndex, rng) -> pd.DataFrame:
    base = {"Central": 9.0e9, "Eastern": 4.1e9, "Northern": 2.6e9, "Western": 4.4e9}
    rows = []
    for region, level in base.items():
        for i, day in enumerate(days):
            if rng.random() < 0.01:
                continue
            value = level * (1 + 0.35 * i / len(days)) * rng.lognormal(0, 0.06)
            rows.append({"date": day.strftime("%Y-%m-%d"), "region": region, "txn_count": int(value / 62000),
                         "txn_value_ugx": f"{value:,.0f}" if rng.random() < 0.05 else round(value)})  # some with commas
    return pd.DataFrame(rows)


def main() -> None:
    cfg = load_yaml("params.yaml")
    sample, out = cfg["sample_data"], ROOT / cfg["paths"]["sources"]
    rng = np.random.default_rng(sample["seed"])
    days = pd.date_range(sample["start_date"], sample["end_date"])
    branches = pd.read_csv(ROOT / "config/reference/branches.csv")
    calendar = pd.read_csv(ROOT / "config/reference/calendar_uganda_2026.csv", parse_dates=["start_date", "end_date"])

    cash = add_faults(simulate_cash(branches, day_flags(days, calendar), rng), branches, rng)
    customers = make_customers(branches, sample["customers"], rng)
    transactions = make_transactions(customers, branches, days, rng)
    mobile = make_mobile_money(days, rng)

    shutil.rmtree(out, ignore_errors=True)   # this folder only ever holds generated files
    for name in ("cash_flows", "customers", "transactions", "mobile_money"):
        (out / name).mkdir(parents=True)
    for arrival, part in cash.groupby("arrival"):
        part.drop(columns="arrival").to_csv(out / f"cash_flows/{arrival.date()}.csv", index=False)
    for day, part in transactions.groupby(transactions["txn_timestamp"].str[:10]):
        part.to_csv(out / f"transactions/{day}.csv", index=False)
    for day, part in mobile.groupby("date"):
        (out / f"mobile_money/{day}.json").write_text(json.dumps(part.to_dict("records")))
    customers.to_csv(out / f"customers/{sample['start_date']}.csv", index=False)
    print(f"Synthetic sources written to {out}: {len(cash):,} cash rows, {len(customers):,} customers, "
          f"{len(transactions):,} transactions, {len(mobile):,} mobile money rows")


if __name__ == "__main__":
    main()
