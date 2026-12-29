"""Remove personal data at the ingestion gate, before anything is stored downstream.

A keyed hash is pseudonymisation, not full anonymisation: whoever holds the key could re-link
records. The outputs that leave the pipeline are branch aggregates with small groups suppressed.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re

import pandas as pd

DROP = ["full_name", "phone", "national_id", "account_no"]
PHONE = re.compile(r"\+?\d[\d\s-]{7,}\d")


def _key() -> bytes:
    key = os.getenv("CAT_HASH_KEY", "")
    if len(key) < 16:
        raise RuntimeError("Set CAT_HASH_KEY (16+ characters). In production it comes from a key vault.")
    return key.encode()


def anonymise_transactions(df: pd.DataFrame) -> pd.DataFrame:
    key = _key()
    out = df.drop(columns=DROP)
    ids = {c: hmac.new(key, c.encode(), hashlib.sha256).hexdigest() for c in out["customer_id"].unique()}
    out["customer_key"] = out.pop("customer_id").map(ids)
    ts = pd.to_datetime(out.pop("txn_ts"))
    age = (ts - pd.to_datetime(out.pop("date_of_birth"))).dt.days / 365.25
    out["age_band"] = pd.cut(age, [0, 30, 45, 60, 200], right=False,
                             labels=["18-29", "30-44", "45-59", "60+"]).astype(str)
    out["date"] = ts.dt.normalize()
    out["narration"] = out["narration"].str.replace(PHONE, "[REDACTED]", regex=True)
    return out


def suppress_small_groups(df: pd.DataFrame, count_col: str, value_cols: list[str], k: int) -> pd.DataFrame:
    out = df.copy()
    small = out[count_col] < k
    out["is_suppressed"] = small
    out[value_cols] = out[value_cols].astype(float)
    out.loc[small, value_cols] = float("nan")
    out.loc[small, count_col] = 0
    return out
