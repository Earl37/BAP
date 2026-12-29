"""The only door to the data. Every read and write is checked against
config/access_policy.yaml and recorded in the privacy audit log."""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import cached_property
from pathlib import Path

import pandas as pd
import yaml

from src.data.audit import AuditLog

ROOT = Path(os.environ.get("CAT_HOME", Path(__file__).resolve().parents[2]))
log = logging.getLogger("cat")


class AccessDenied(PermissionError):
    pass


def load_yaml(name: str) -> dict:
    return yaml.safe_load((ROOT / "config" / name).read_text(encoding="utf-8"))


def secret(name: str) -> bytes:
    """Read a key from the environment (Azure Key Vault in production)."""
    value = os.environ.get(name)
    if value:
        return value.encode()
    if os.environ.get("CAT_ENV") == "demo":
        return f"demo-only-{name}".encode()
    raise RuntimeError(f"{name} is not set. Set it, or set CAT_ENV=demo to run on synthetic data.")


@dataclass
class RunContext:
    """What every pipeline step needs to know about the run."""
    run_date: date
    run_id: str
    params: dict = field(default_factory=lambda: load_yaml("params.yaml"))

    @cached_property
    def audit(self) -> AuditLog:
        return AuditLog(ROOT / self.params["paths"]["audit_log"], secret("CAT_AUDIT_KEY"))

    @property
    def report_dir(self) -> Path:
        path = ROOT / self.params["paths"]["reports"] / str(self.run_date)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def store(self, step: str, role: str, purpose: str, user: str | None = None) -> "DataStore":
        return DataStore(self, step, role, purpose, user or role)

    def save_report(self, name: str, content: dict) -> None:
        (self.report_dir / name).write_text(json.dumps(content, indent=2, default=str), encoding="utf-8")

    def load_report(self, name: str) -> dict:
        return json.loads((self.report_dir / name).read_text(encoding="utf-8"))


class DataStore:
    def __init__(self, ctx: RunContext, step: str, role: str, purpose: str, user: str):
        self.ctx, self.step, self.role, self.purpose, self.user = ctx, step, role, purpose, user
        self.registry, self.policy = load_yaml("datasets.yaml"), load_yaml("access_policy.yaml")

    # ---------- access control and logging ----------
    def _log(self, action: str, dataset: str, outcome: str = "allowed", **extra) -> None:
        zone = self.registry[dataset]["zone"]
        self.ctx.audit.record(run_id=self.ctx.run_id, step=self.step, user=self.user, role=self.role,
                              purpose=self.purpose, action=action, dataset=dataset, zone=zone,
                              classification=self.policy["zones"][zone]["classification"],
                              outcome=outcome, **extra)

    def authorise(self, action: str, dataset: str) -> dict:
        spec = self.registry[dataset]
        role = self.policy["roles"].get(self.role, {})
        allowed = (spec["zone"] in role.get(action, [])
                   and self.purpose in self.policy["approved_purposes"]
                   and dataset in role.get("only_datasets", [dataset]))
        if not allowed:
            self._log(action, dataset, outcome="denied")
            raise AccessDenied(f"{self.role} may not {action} {dataset} for {self.purpose}")
        return spec

    def path(self, dataset: str) -> Path:
        return ROOT / self.registry[dataset]["path"].format(run=self.ctx.run_date)

    def partitions(self, dataset: str) -> list[Path]:
        """Daily files up to and including the run date."""
        files = sorted(f for f in self.path(dataset).glob("*.*") if f.suffix != ".tmp")
        return [f for f in files if f.stem <= str(self.ctx.run_date)]

    # ---------- reads and writes ----------
    def read(self, dataset: str, row_filter: str | None = None) -> pd.DataFrame:
        spec = self.authorise("read", dataset)
        if spec.get("partitioned"):
            files = self.partitions(dataset)
            if not files:
                raise FileNotFoundError(f"No files for {dataset} up to {self.ctx.run_date}")
            df = pd.concat([self._load(f, as_text=True) for f in files], ignore_index=True)
        else:
            files = [self.path(dataset)]
            df = self._load(files[0])
        column = self.policy["roles"][self.role].get("row_filter")
        if column:
            if not row_filter:
                self._log("read", dataset, outcome="denied")
                raise AccessDenied(f"{self.role} must name the {column} to read")
            df = df[df[column] == row_filter]
        self._log("read", dataset, rows=len(df), files=len(files), columns=list(df.columns))
        return df

    def write(self, dataset: str, df: pd.DataFrame, inputs: list[str], change: str) -> None:
        """Save a table and log what it was made from (its lineage) and what was done."""
        self.authorise("write", dataset)
        content = self._save(df, self.path(dataset))
        self._log("write", dataset, rows=len(df), columns=list(df.columns), inputs=inputs,
                  transformation=change, sha256=hashlib.sha256(content).hexdigest())

    def write_partitions(self, dataset: str, parts: dict[str, pd.DataFrame], inputs: list[str], change: str) -> None:
        """Save one file per arrival date, logged as a single event."""
        self.authorise("write", dataset)
        digest = hashlib.sha256()
        for name, df in parts.items():
            digest.update(self._save(df, self.path(dataset) / f"{name}.parquet"))
        self._log("write", dataset, rows=sum(map(len, parts.values())), files=len(parts), inputs=inputs,
                  transformation=change, sha256=digest.hexdigest())

    @staticmethod
    def _save(df: pd.DataFrame, target: Path) -> bytes:
        target.parent.mkdir(parents=True, exist_ok=True)
        buffer = io.BytesIO()
        df.to_parquet(buffer, index=False)
        temporary = target.with_suffix(".tmp")
        temporary.write_bytes(buffer.getvalue())
        temporary.replace(target)   # a crash never leaves a half-written table
        return buffer.getvalue()

    def read_partitions(self, dataset: str, skip: set[str] = frozenset()) -> dict[str, pd.DataFrame]:
        """Read daily files one by one, leaving out dates already processed."""
        self.authorise("read", dataset)
        parts = {f.stem: self._load(f, as_text=True) for f in self.partitions(dataset) if f.stem not in skip}
        self._log("read", dataset, rows=sum(map(len, parts.values())), files=len(parts))
        return parts

    def copy_new_partitions(self, source: str, target: str) -> int:
        """Incremental load: copy only the daily files not yet landed, byte for byte."""
        self.authorise("read", source)
        self.authorise("write", target)
        folder = self.path(target)
        folder.mkdir(parents=True, exist_ok=True)
        # The first load takes all history. Later loads must not bring back files retention has deleted.
        days = self.policy["zones"][self.registry[target]["zone"]]["retention_days"]
        first_load = not any(folder.iterdir())
        oldest = "" if first_load or days is None else str(self.ctx.run_date - timedelta(days=days))
        digest, copied = hashlib.sha256(), 0
        for file in self.partitions(source):
            if (folder / file.name).exists() or file.stem < oldest:
                continue            # raw files are never overwritten
            content = file.read_bytes()
            digest.update(content)
            (folder / file.name).write_bytes(content)
            copied += 1
        self._log("read", source, files=copied)
        self._log("write", target, files=copied, inputs=[source],
                  transformation="unchanged copy of new daily files", sha256=digest.hexdigest())
        return copied

    def delete(self, dataset: str, file: Path, reason: str) -> None:
        self.authorise("delete", dataset)
        file.unlink()
        self._log("delete", dataset, file=file.name, reason=reason)

    @staticmethod
    def _load(file: Path, as_text: bool = False) -> pd.DataFrame:
        if file.suffix == ".parquet":
            return pd.read_parquet(file)
        if file.suffix == ".json":
            return pd.DataFrame(json.loads(file.read_text(encoding="utf-8")))
        return pd.read_csv(file, dtype=str if as_text else None)
