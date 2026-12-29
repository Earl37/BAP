"""Privacy audit log: append-only JSON lines, each entry chained to the last by SHA-256.

Changing, removing or reordering an entry breaks the chain, and verify() reports where.
Truncating the end is only detectable if the last hash is also stored elsewhere.
"""
from __future__ import annotations

import fcntl
import getpass
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

GENESIS = "0" * 64


def _digest(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


class AuditLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, *, role: str, action: str, dataset: str, purpose: str,
               status: str = "OK", rows: int | None = None, detail: str = "") -> dict:
        # Lock, because Airflow runs ingest tasks in parallel.
        with open(self.path, "a+", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0)
            lines = f.read().splitlines()
            prev = json.loads(lines[-1])["hash"] if lines else GENESIS
            entry = {
                "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
                "run_id": os.getenv("CAT_RUN_ID", "manual"),
                "actor": os.getenv("CAT_ACTOR", getpass.getuser()),
                "role": role, "action": action, "dataset": dataset, "purpose": purpose,
                "status": status, "rows": rows, "detail": detail, "prev_hash": prev,
            }
            entry["hash"] = _digest(entry)
            f.write(json.dumps(entry) + "\n")
        return entry

    def verify(self) -> tuple[bool, str]:
        prev = GENESIS
        lines = self.path.read_text(encoding="utf-8").splitlines()
        for n, line in enumerate(lines, 1):
            e = json.loads(line)
            if e["prev_hash"] != prev or e["hash"] != _digest(e):
                return False, f"chain broken at entry {n}"
            prev = e["hash"]
        return True, f"{len(lines)} entries intact"
