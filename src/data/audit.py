"""Privacy audit log: one JSON line for every data access, transformation, deletion or refusal.

Each line carries an HMAC of its content plus the previous line's HMAC, so an edited,
removed or reordered line breaks the chain. The newest HMAC is also kept in a ".head"
file, which exposes a log cut short at the end. In production the log also ships to
write-once storage, because someone who holds the key could rebuild both files.
"""
from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
from datetime import datetime, timezone
from pathlib import Path

GENESIS = "0" * 64


class AuditLog:
    def __init__(self, path: Path, key: bytes):
        self.path, self.key = Path(path), key
        self.head = self.path.with_suffix(".head")
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _sign(self, body: dict) -> str:
        text = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
        return hmac.new(self.key, text.encode(), hashlib.sha256).hexdigest()

    def record(self, **event) -> dict:
        """Append one event. A file lock keeps the chain intact when tasks run in parallel."""
        with open(self.path.with_suffix(".lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            count, previous = self._read_head()
            body = {"seq": count + 1, "timestamp": datetime.now(timezone.utc).isoformat(),
                    **event, "prev_hash": previous}
            body = json.loads(json.dumps(body, default=str))
            body["hash"] = self._sign(body)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(body) + "\n")
            self.head.write_text(f"{body['seq']} {body['hash']}")
        return body

    def _read_head(self) -> tuple[int, str]:
        if self.head.exists():
            count, digest = self.head.read_text().split()
            return int(count), digest
        if self.path.exists() and self.path.stat().st_size:
            raise RuntimeError("Audit log has lines but its .head file is missing; investigate before writing")
        return 0, GENESIS

    def events(self, run_id: str | None = None) -> list[dict]:
        if not self.path.exists():
            return []
        with open(self.path, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
        return [r for r in rows if run_id is None or r.get("run_id") == run_id]

    def verify(self) -> tuple[bool, str]:
        """Recompute the whole chain. Returns (is_intact, message)."""
        previous, n = GENESIS, 0
        for n, row in enumerate(self.events(), start=1):
            stated = row.pop("hash")
            if row["seq"] != n or row["prev_hash"] != previous:
                return False, f"Chain broken at line {n}: a line was removed, added or moved"
            if not hmac.compare_digest(self._sign(row), stated):
                return False, f"Line {n} was changed after it was written"
            previous = stated
        if self._read_head() != (n, previous):
            return False, "Newest lines are missing from the log"
        return True, f"{n} events verified"
