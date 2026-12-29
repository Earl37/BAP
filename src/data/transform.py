"""Feature building and integration. All lagged features use earlier days only."""
from __future__ import annotations

import pandas as pd

from src.data.clean import usual_level

DIGITAL = ["mobile_app", "mobile_money", "card"]


def cash_features(cash: pd.DataFrame, weeks: int) -> pd.DataFrame:
    df = cash.sort_values(["location_id", "business_date"], ignore_index=True)
    df["net_withdrawals_ugx"] = df["withdrawals_ugx"] - df["deposits_ugx"]

    # When a site runs dry, recorded withdrawals understate demand. Left alone, a model would
    # learn that short branches need less cash. Demand on those days is lifted to its usual level.
    normal = df.assign(w=df["withdrawals_ugx"].where(df["cash_out_flag"] == 0))
    level = usual_level(normal, "w", weeks)
    short = df["cash_out_flag"].eq(1) & level.gt(df["withdrawals_ugx"])
    df["demand_adjusted_ugx"] = df["withdrawals_ugx"].where(~short, level)
    df["is_demand_adjusted"] = short

    by_site = df.groupby("location_id")["demand_adjusted_ugx"]
    df["demand_lag_1"] = by_site.shift(1)
    df["demand_mean_7"] = by_site.transform(lambda s: s.shift().rolling(7, min_periods=3).mean())
    df["demand_mean_28"] = by_site.transform(lambda s: s.shift().rolling(28, min_periods=7).mean())
    week_ago = df[["location_id", "business_date", "demand_adjusted_ugx"]].rename(columns={"demand_adjusted_ugx": "demand_same_day_last_week"})
    week_ago["business_date"] += pd.Timedelta(days=7)
    return df.merge(week_ago, on=["location_id", "business_date"], how="left")


def digital_share(tx: pd.DataFrame, customers: pd.DataFrame, k: int) -> pd.DataFrame:
    """Digital share of transactions by region and day, over the previous 28 days."""
    joined = tx.merge(customers[["customer_key", "region"]], on="customer_key")
    joined = joined[joined["channel"] != "unknown"]
    joined["is_digital"] = joined["channel"].isin(DIGITAL)
    dates = pd.date_range(tx["business_date"].min(), tx["business_date"].max())
    rows = []
    for region, part in joined.groupby("region"):
        for day in dates:
            window = part[part["business_date"].between(day - pd.Timedelta(days=28), day - pd.Timedelta(days=1))]
            enough = window["customer_key"].nunique() >= k      # distinct people, not transactions
            rows.append((region, day, window["is_digital"].mean() if enough else None))
    return pd.DataFrame(rows, columns=["region", "business_date", "digital_share_28d"]).astype({"digital_share_28d": float})


def segment_table(tx: pd.DataFrame, customers: pd.DataFrame) -> pd.DataFrame:
    """Customer behaviour grouped by area and digital use. Contains groups, never people."""
    known = tx[tx["channel"] != "unknown"]
    person = known.assign(is_digital=known["channel"].isin(DIGITAL)).groupby("customer_key").agg(
        digital_share=("is_digital", "mean"), transactions=("is_digital", "size"),
        value_ugx=("amount_ugx", "sum")).reset_index()
    person = person.merge(customers, on="customer_key")
    person["usage_group"] = pd.cut(person["digital_share"], [-0.01, 0.35, 0.65, 1.0],
                                   labels=["mostly cash", "mixed", "mostly digital"]).astype(str)
    return person.groupby(["region", "area_type", "usage_group"]).agg(
        customers=("customer_key", "size"), mean_digital_share=("digital_share", "mean"),
        mean_transactions=("transactions", "mean"), median_value_ugx=("value_ugx", "median")).round(3).reset_index()


def integrate(cash: pd.DataFrame, calendar: pd.DataFrame, mobile: pd.DataFrame, digital: pd.DataFrame,
              run_id: str) -> pd.DataFrame:
    n = len(cash)
    mobile = mobile.sort_values(["region", "business_date"])
    mobile["mobile_money_7d_ugx"] = mobile.groupby("region")["mobile_money_ugx"].transform(
        lambda s: s.shift().rolling(7, min_periods=3).mean())
    out = cash.merge(calendar, on="business_date", how="left", validate="many_to_one")
    out = out.merge(mobile[["region", "business_date", "mobile_money_7d_ugx"]], on=["region", "business_date"],
                    how="left", validate="many_to_one")
    out = out.merge(digital, on=["region", "business_date"], how="left", validate="many_to_one")
    if len(out) != n:
        raise ValueError("Integration changed the number of rows")
    out["day_of_week"] = out["business_date"].dt.day_of_week
    out["run_id"] = run_id     # every row can be traced to the run that made it
    return out
