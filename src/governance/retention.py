"""Apply config/retention.yaml. Dry run unless apply=True. The audit log is never deleted here."""
from __future__ import annotations

import time

from src.governance.store import Store, load_config


def enforce(store: Store, apply: bool = False) -> list[str]:
    expired = []
    for zone, rule in load_config("retention")["zones"].items():
        if zone == "audit":
            continue
        limit = time.time() - rule["days"] * 86400
        for f in sorted((store.root / zone).glob("*")):
            if f.is_file() and f.stat().st_mtime < limit:
                expired.append(f"{zone}/{f.name}")
                if apply:
                    f.unlink()
                store.log("DELETE" if apply else "RETENTION_DUE", f"{zone}/{f.name}",
                          detail=f"older than {rule['days']} days")
    store.log("RETENTION_CHECK", "all zones", detail=f"{len(expired)} files past limit, apply={apply}")
    return expired
