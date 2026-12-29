"""The only door to the data: every read and write is role-checked and logged."""
from __future__ import annotations

import os
from fnmatch import fnmatch
from pathlib import Path

import pandas as pd
import yaml

from src.governance.audit import AuditLog

ROOT = Path(__file__).resolve().parents[2]
RAW_FORMATS = {"cash_flows": "csv", "customer_transactions": "csv", "branch_register": "csv",
               "mobile_money": "jsonl", "calendar": "json"}


def load_config(name: str) -> dict:
    return yaml.safe_load((ROOT / "config" / f"{name}.yaml").read_text())


class Store:
    def __init__(self, role: str = "pipeline_service", purpose: str = "cash_forecasting",
                 root: Path | None = None):
        self.root = Path(root or os.getenv("CAT_DATA_DIR", ROOT / "data"))
        self.role, self.purpose = role, purpose
        self.policy = load_config("access_policy")
        self.audit = AuditLog(self.root / "audit" / "privacy_audit.jsonl")

    def _authorise(self, mode: str, dataset: str) -> None:
        rules = self.policy["roles"].get(self.role, {})
        ok = any(fnmatch(dataset, p) for p in rules.get(mode, []))
        why = f"role may not {mode}"
        if self.purpose not in self.policy["allowed_purposes"]:
            ok, why = False, "purpose not approved"
        if not ok:
            self.audit.record(role=self.role, action=mode.upper(), dataset=dataset,
                              purpose=self.purpose, status="DENIED", detail=why)
            raise PermissionError(f"{self.role} {mode} {dataset}: {why}")

    def path(self, dataset: str) -> Path:
        zone, name = dataset.split("/")
        ext = RAW_FORMATS[name] if zone == "raw" else "parquet"
        return self.root / zone / f"{name}.{ext}"

    def read(self, dataset: str, branch_id: str | None = None) -> pd.DataFrame:
        self._authorise("read", dataset)
        needs_branch = self.policy["roles"][self.role].get("row_filter") == "branch_id"
        if needs_branch and not branch_id:
            self.audit.record(role=self.role, action="READ", dataset=dataset, purpose=self.purpose,
                              status="DENIED", detail="branch_id required")
            raise PermissionError("branch managers must name their branch")
        p = self.path(dataset)
        if p.suffix == ".csv":
            df = pd.read_csv(p, dtype={"branch_id": str, "date": str})
        elif p.suffix == ".jsonl":
            df = pd.read_json(p, lines=True, convert_dates=False)
        elif p.suffix == ".json":
            df = pd.read_json(p, convert_dates=False)
        else:
            df = pd.read_parquet(p)
        if needs_branch:
            df = df[df["branch_id"] == branch_id]
        self.audit.record(role=self.role, action="READ", dataset=dataset, purpose=self.purpose,
                          rows=len(df))
        return df

    def write(self, df: pd.DataFrame, dataset: str, detail: str = "") -> None:
        self._authorise("write", dataset)
        p = self.path(dataset)
        p.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(p, index=False)
        self.audit.record(role=self.role, action="WRITE", dataset=dataset, purpose=self.purpose,
                          rows=len(df), detail=detail)

    def log(self, action: str, dataset: str, rows: int | None = None, detail: str = "",
            status: str = "OK") -> None:
        self.audit.record(role=self.role, action=action, dataset=dataset, purpose=self.purpose,
                          rows=rows, detail=detail, status=status)
