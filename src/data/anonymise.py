"""Remove personal data from the raw customer extracts, following config/pii_rules.yaml.

A keyed hash (HMAC-SHA-256) replaces the customer ID. A plain hash would not be enough:
customer numbers are short, so anyone could hash every possible number and match them.
The result is pseudonymised, not anonymous, until it is aggregated to groups of k or more.
"""
from __future__ import annotations

import hashlib
import hmac
import re

import pandas as pd


class PrivacyError(ValueError):
    pass


def pseudonym(value: str, key: bytes) -> str:
    return hmac.new(key, str(value).strip().encode(), hashlib.sha256).hexdigest()[:32]


def check_rules_cover(df: pd.DataFrame, rules: dict, table: str) -> None:
    """Fail closed: a new source column cannot slip through without a privacy decision."""
    unknown = sorted(set(df.columns) - set(rules))
    if unknown:
        raise PrivacyError(f"No privacy rule for {table} columns {unknown}; add one to config/pii_rules.yaml")


def age_band(born: pd.Series, on: pd.Timestamp, bands: list) -> pd.Series:
    age = ((on - pd.to_datetime(born, errors="coerce")).dt.days // 365.25)
    labels = pd.Series(pd.NA, index=born.index, dtype="object")
    for low, high in bands:
        labels[age.between(low, high)] = f"{low}+" if high >= 100 else f"{low}-{high}"
    return labels


def pseudonymise_customers(raw: pd.DataFrame, rules: dict, key: bytes) -> pd.DataFrame:
    check_rules_cover(raw, rules, "customers")
    latest = raw.drop_duplicates("customer_id", keep="last")
    return pd.DataFrame({
        "customer_key": latest["customer_id"].map(lambda v: pseudonym(v, key)),
        "home_branch_id": latest["home_branch_id"].str.strip().str.upper(),
        "opened_year": pd.to_datetime(latest["opened_on"], errors="coerce").dt.year,
    }).reset_index(drop=True)


def pseudonymise_transactions(raw: pd.DataFrame, rules: dict, key: bytes) -> pd.DataFrame:
    check_rules_cover(raw, rules, "transactions")
    keys = {c: pseudonym(c, key) for c in raw["customer_id"].dropna().unique()}
    return pd.DataFrame({
        "transaction_id": raw["transaction_id"],
        "customer_key": raw["customer_id"].map(keys),
        "business_date": pd.to_datetime(raw["txn_timestamp"], errors="coerce").dt.normalize(),
        "channel": raw["channel"],
        "direction": raw["direction"],
        "amount_ugx": pd.to_numeric(raw["amount_ugx"], errors="coerce"),
    })


def fairness_table(raw: pd.DataFrame, branches: pd.DataFrame, on: pd.Timestamp, bands: list, k: int) -> tuple[pd.DataFrame, int]:
    """Protected attributes for bias tests only. It holds no ID or key, so it cannot be
    joined back to a customer, and any combination shared by fewer than k people is removed."""
    latest = raw.drop_duplicates("customer_id", keep="last")
    table = pd.DataFrame({
        "gender": latest["gender"].str.strip().str.upper(),
        "age_band": age_band(latest["date_of_birth"], on, bands),
        "region": latest["home_branch_id"].map(branches.set_index("branch_id")["region"]),
    }).dropna()
    size = table.groupby(list(table.columns))["gender"].transform("size")
    kept = table[size >= k].sort_values(list(table.columns)).reset_index(drop=True)   # sorting hides source order
    return kept, len(latest) - len(kept)


def suppress_small_groups(df: pd.DataFrame, count_column: str, k: int) -> pd.DataFrame:
    return df[df[count_column] >= k].reset_index(drop=True)


def scan_for_pii(df: pd.DataFrame, rules: dict) -> list[str]:
    """Last check before publishing: forbidden column names and tell-tale text patterns."""
    findings = [f"forbidden column: {c}" for c in df.columns if c.lower() in rules["forbidden_columns"]]
    for column in df.select_dtypes(include=["object", "string"]).columns:
        values = df[column].dropna().astype(str).drop_duplicates()
        for name, pattern in rules["patterns"].items():
            hits = values.map(lambda v, p=pattern: bool(re.search(p, v))).sum()
            if hits:
                findings.append(f"{name} pattern in column {column} ({hits} distinct values)")
    return findings
