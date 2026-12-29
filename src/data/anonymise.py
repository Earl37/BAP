"""Remove or disguise identifiers at the ingestion gate, before anything is stored downstream.

A keyed hash is pseudonymisation, not full anonymisation: whoever holds the key could re-link
records. Only grouped figures, with small groups hidden, leave the silver zone.
"""
from __future__ import annotations

import hashlib
import hmac
import os

import pandas as pd

# The planning workbook has no customer identifiers. If a future extract has them, they are dropped.
CUSTOMER_PII = ["Customer Name", "Phone", "National ID", "Account No"]


def _key() -> bytes:
    key = os.getenv("CAT_HASH_KEY", "")
    if len(key) < 16:
        raise RuntimeError("Set CAT_HASH_KEY (16+ characters). In production it comes from a key vault.")
    return key.encode()


def _hash(values: pd.Series, prefix: str) -> pd.Series:
    key = _key()
    codes = {v: prefix + hmac.new(key, str(v).encode(), hashlib.sha256).hexdigest()[:16] for v in values.unique()}
    return values.map(codes)


def anonymise_transactions(df: pd.DataFrame) -> pd.DataFrame:
    """Transaction and teller IDs are hashed, clock time becomes part of day, ATM machine IDs stay."""
    out = df.drop(columns=[c for c in CUSTOMER_PII if c in df])
    out["Txn ID"] = _hash(out["Txn ID"].astype(str), "T-")
    terminal = out["Teller / ATM ID"].astype(str)
    is_atm = terminal.str.startswith("ATM")
    out["Teller / ATM ID"] = terminal.where(is_atm, _hash(terminal, "S-"))
    hour = out["Time"].astype(str).str[:2].astype(int)
    out["Time"] = pd.cut(hour, [-1, 11, 16, 23], labels=["morning", "afternoon", "evening"]).astype(str)
    return out.rename(columns={"Time": "Part of Day"})


def suppress_small_groups(df: pd.DataFrame, count_col: str, value_cols: list[str], k: int) -> pd.DataFrame:
    out = df.copy()
    small = out[count_col] < k
    out["is_suppressed"] = small
    out[value_cols] = out[value_cols].astype(float)
    out.loc[small, value_cols] = float("nan")
    out.loc[small, count_col] = 0
    return out
