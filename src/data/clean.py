"""Cleaning rules. Every changed or estimated value is flagged, never silently replaced."""
from __future__ import annotations

import numpy as np
import pandas as pd

FLOWS = ["withdrawals_ugx", "deposits_ugx", "replenishment_ugx"]
MONEY = ["opening_balance_ugx", *FLOWS, "closing_balance_ugx"]


def parse_dates(text: pd.Series) -> pd.Series:
    """Accept ISO and day/month/year. Formats are tried explicitly so 03/04 is never guessed."""
    text = text.astype("string").str.strip()
    iso = pd.to_datetime(text, format="%Y-%m-%d", errors="coerce")
    return iso.fillna(pd.to_datetime(text, format="%d/%m/%Y", errors="coerce"))


def location_table(branches: pd.DataFrame) -> pd.DataFrame:
    """One row for each branch counter and each ATM."""
    rows = []
    for b in branches.itertuples():
        rows.append((b.branch_id, b.branch_id, "BRANCH"))
        rows += [(f"{b.branch_id}-ATM{k}", b.branch_id, "ATM") for k in range(1, b.atm_count + 1)]
    sites = pd.DataFrame(rows, columns=["location_id", "branch_id", "location_type"])
    return sites.merge(branches[["branch_id", "branch_name", "region", "area_type"]], on="branch_id")


def expected_days(sites: pd.DataFrame, calendar: pd.DataFrame, start, end) -> pd.DataFrame:
    """Every location-day that should have a return. Branches close on Sundays and holidays; ATMs do not."""
    days = calendar.loc[calendar["business_date"].between(start, end), ["business_date", "is_holiday"]]
    grid = sites.merge(days, how="cross")
    closed = (grid["location_type"] == "BRANCH") & (grid["is_holiday"] | (grid["business_date"].dt.day_of_week == 6))
    return grid[~closed].drop(columns="is_holiday")


def usual_level(df: pd.DataFrame, column: str, weeks: int) -> pd.Series:
    """Median of the same weekday over the previous weeks. Past values only, so nothing leaks from the future."""
    order = df.sort_values(["location_id", "business_date"])
    by_weekday = order.groupby(["location_id", order["business_date"].dt.day_of_week])[column]
    level = by_weekday.transform(lambda s: s.shift().rolling(weeks, min_periods=2).median())
    recent = order.groupby("location_id")[column].transform(lambda s: s.shift().expanding(min_periods=1).median())
    return level.fillna(recent).reindex(df.index)


def standardise(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw.copy()
    df["location_id"] = df["location_id"].str.strip().str.upper()
    df["business_date"] = parse_dates(df["business_date"])
    df["extracted_at"] = pd.to_datetime(df["extracted_at"], errors="coerce")
    for column in [*MONEY, "cash_out_flag"]:
        df[column] = pd.to_numeric(df[column], errors="coerce")
    return df


def _distance(value: float, level: float) -> float:
    """How far a figure is from its usual level, as a ratio."""
    return abs(np.log((max(value, 0) + 1) / (level + 1)))


def repair_row(row: pd.Series, usual: dict, tolerance: float) -> tuple[pd.Series, str]:
    """Use the cash identity (opening + deposits + deliveries - withdrawals = closing) to fix one row."""
    signs = {"opening_balance_ugx": 1, "deposits_ugx": 1, "replenishment_ugx": 1,
             "withdrawals_ugx": -1, "closing_balance_ugx": -1}
    missing = [c for c in signs if pd.isna(row[c])]
    if missing:                     # with a figure missing, a wrong sign cannot be found from the balance
        row[FLOWS] = row[FLOWS].abs()
    if len(missing) > 1:
        return row, "unresolved"
    if len(missing) == 1:
        column = missing[0]
        value = -sum(row[c] * s for c, s in signs.items() if c != column) * signs[column]
        if value < -tolerance:
            return row, "unresolved"
        row[column] = max(value, 0)
        return row, "filled_from_balance"
    gap = sum(row[c] * s for c, s in signs.items())
    if abs(gap) <= tolerance and (row[FLOWS] >= 0).all():
        return row, "none"
    # One figure is wrong. Correct the flow whose replacement moves it closest to its usual level.
    best, best_gain = None, 0.0
    for column in FLOWS[:2]:
        value = row[column] - gap * signs[column]
        level = usual.get(column)
        if value < 0 or not level or pd.isna(level):
            continue
        gain = _distance(row[column], level) - _distance(value, level)
        if gain > best_gain:
            best, best_gain, fixed = column, gain, value
    if best is None:
        return row, "unresolved"
    row[best] = fixed
    return row, "corrected_from_balance"


def clean_cash_flows(raw: pd.DataFrame, sites: pd.DataFrame, calendar: pd.DataFrame, run_date,
                     tolerance: float, weeks: int) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    df = standardise(raw)
    stats = {"rows_received": len(df)}

    bad = ~df["location_id"].isin(sites["location_id"]) | df["business_date"].isna()
    quarantine = df[bad].assign(reason=np.where(df.loc[bad, "business_date"].isna(), "unreadable date", "unknown location"))
    df = df[~bad]
    stats["rows_quarantined"] = len(quarantine)

    before = len(df)
    df = df.sort_values("extracted_at").drop_duplicates(["location_id", "business_date"], keep="last")
    stats["duplicates_removed"] = before - len(df)

    # Add a row for each return that never arrived, so a gap is visible instead of silent.
    grid = expected_days(sites, calendar, df["business_date"].min(), pd.Timestamp(run_date))
    df = grid.merge(df.drop(columns="location_type"), on=["location_id", "business_date"], how="left", indicator=True)
    df["is_reported"] = df["_merge"].eq("both") & df[["withdrawals_ugx", "deposits_ugx"]].notna().all(axis=1)
    df = df.sort_values(["location_id", "business_date"], ignore_index=True)
    missing_return = df["_merge"].eq("left_only")
    df = df.drop(columns="_merge")
    stats["missing_returns"] = int(missing_return.sum())

    usual = {c: usual_level(df.assign(**{c: df[c].abs()}), c, weeks) for c in FLOWS[:2]}
    df["repair"] = "none"
    # One day's closing balance is the next day's opening balance, so each can stand in for the other.
    by_site = df.groupby("location_id")
    for column, neighbour in (("closing_balance_ugx", by_site["opening_balance_ugx"].shift(-1)),
                              ("opening_balance_ugx", by_site["closing_balance_ugx"].shift())):
        fill = df[column].isna() & neighbour.notna() & ~missing_return
        df.loc[fill, column] = neighbour[fill]
        df.loc[fill, "repair"] = "filled_from_balance"
    gap = (df["opening_balance_ugx"] + df["deposits_ugx"] + df["replenishment_ugx"]
           - df["withdrawals_ugx"] - df["closing_balance_ugx"]).abs()
    suspect = (gap.isna() | (gap > tolerance) | (df[FLOWS] < 0).any(axis=1)) & ~missing_return
    for i in df.index[suspect]:
        fixed, how = repair_row(df.loc[i, MONEY].astype(float), {c: usual[c][i] for c in usual}, tolerance)
        df.loc[i, MONEY] = fixed.to_numpy()
        if how != "none":
            df.loc[i, "repair"] = how

    # Rows still incomplete are estimated from the location's usual level and its neighbours' balances.
    estimate = missing_return | df["repair"].eq("unresolved")
    next_open = df.groupby("location_id")["opening_balance_ugx"].shift(-1)
    for i in df.index[estimate]:
        opening = df.at[i, "opening_balance_ugx"]
        if pd.isna(opening):
            # Read the row above as it stands now, so runs of missing days chain correctly.
            follows = i > 0 and df.at[i - 1, "location_id"] == df.at[i, "location_id"]
            opening = df.at[i - 1, "closing_balance_ugx"] if follows else next_open[i]
            opening = 0.0 if pd.isna(opening) else opening
        out = 0.0 if pd.isna(usual["withdrawals_ugx"][i]) else usual["withdrawals_ugx"][i]
        paid_in = 0.0 if pd.isna(usual["deposits_ugx"][i]) else usual["deposits_ugx"][i]
        closing = df.at[i, "closing_balance_ugx"]
        if pd.isna(closing):
            closing = next_open[i]
        if pd.isna(closing):
            closing = max(opening + paid_in - out, 0.0)
        delivery = closing - (opening + paid_in - out)
        if delivery < 0:
            out, delivery = out - delivery, 0.0
        df.loc[i, MONEY] = [opening, out, paid_in, delivery, closing]
        df.at[i, "repair"] = "estimated"

    df["cash_out_flag"] = df["cash_out_flag"].fillna(0).astype(int)
    stats["repairs"] = {k: int(v) for k, v in df["repair"].value_counts().items()}
    stats["rows_out"] = len(df)
    stats["completeness"] = round(float(df["is_reported"].mean()), 4)
    return df.drop(columns="extracted_at"), quarantine, stats


def clean_calendar(raw: pd.DataFrame, start, end, payday_start: int, payday_end: int) -> pd.DataFrame:
    """Expand events into one row per day."""
    raw = raw.drop_duplicates()
    begin, finish = parse_dates(raw["start_date"]), parse_dates(raw["end_date"])
    days = pd.DataFrame({"business_date": pd.date_range(start, end)})
    days["is_holiday"], days["is_school_fees"], days["event_name"] = False, False, ""
    for a, b, kind, name in zip(begin, finish, raw["event_type"], raw["event_name"], strict=True):
        inside = days["business_date"].between(a, b)
        days.loc[inside, "is_school_fees" if kind == "school_fees" else "is_holiday"] = True
        if kind != "school_fees":
            days.loc[inside, "event_name"] = name
    day = days["business_date"].dt.day
    days["is_payday_window"] = (day >= payday_start) | (day <= payday_end)
    holidays = days.loc[days["is_holiday"], "business_date"].to_numpy()
    position = np.searchsorted(holidays, days["business_date"].to_numpy())
    ahead = np.append(holidays, np.datetime64("NaT", "us"))[position]
    days["days_to_holiday"] = (pd.Series(ahead) - days["business_date"]).dt.days.clip(upper=30).fillna(30).astype(int)
    return days


def clean_transactions(tx: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    n = len(tx)
    out = tx.drop_duplicates("transaction_id")
    stats = {"rows_received": n, "duplicates_removed": n - len(out)}
    usable = out["amount_ugx"].gt(0) & out["business_date"].notna() & out["customer_key"].notna()
    stats["rows_without_amount_or_date"] = int((~usable).sum())
    out = out[usable].copy()
    stats["channel_unknown"] = int(out["channel"].isna().sum())
    out["channel"] = out["channel"].fillna("unknown")
    stats["rows_out"] = len(out)
    return out.drop(columns="transaction_id").reset_index(drop=True), stats


def clean_mobile_money(raw: pd.DataFrame, end) -> tuple[pd.DataFrame, dict]:
    df = raw.copy()
    df["business_date"] = parse_dates(df["date"])
    df["mobile_money_ugx"] = pd.to_numeric(df["txn_value_ugx"].astype(str).str.replace(",", ""), errors="coerce")
    df = df.drop_duplicates(["region", "business_date"], keep="last")
    grid = pd.MultiIndex.from_product([sorted(df["region"].unique()), pd.date_range(df["business_date"].min(), end)],
                                      names=["region", "business_date"])
    out = df.set_index(["region", "business_date"])[["mobile_money_ugx"]].reindex(grid)
    stats = {"rows_received": len(raw), "days_filled_forward": int(out["mobile_money_ugx"].isna().sum())}
    out["is_estimated"] = out["mobile_money_ugx"].isna()
    out["mobile_money_ugx"] = out.groupby(level="region")["mobile_money_ugx"].ffill()   # last known value, no look-ahead
    stats["rows_out"] = len(out)
    return out.reset_index(), stats
