from __future__ import annotations

import json
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Generator

from assistant.config import Settings


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Run:
    run_id: str
    started_at: str
    started_at_unix: float
    status: str = "running"
    duration_seconds: float | None = None
    cost: float | None = None


class RunTracker:
    """Records per-run observability entries locally under `<data_dir>/runs/runs.jsonl`."""

    def __init__(self, settings: Settings):
        self.enabled = settings.observability_enabled
        self.storage_path = settings.data_dir / "runs" / "runs.jsonl"
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)

    def _save(self, run: Run) -> None:
        if not self.enabled:
            return
        finished = _utc_now()
        record = {
            "run_id": run.run_id,
            "started_at": run.started_at,
            "started_at_unix": run.started_at_unix,
            "finished_at": finished.isoformat(),
            "finished_at_unix": round(finished.timestamp(), 6),
            "status": run.status,
            "duration_seconds": run.duration_seconds,
            "cost": run.cost,
        }
        with self.storage_path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record) + "\n")

    def list_runs(self, *, limit: int = 20) -> list[dict]:
        if not self.storage_path.exists():
            return []
        lines = self.storage_path.read_text(encoding="utf-8").splitlines()
        entries = [json.loads(line) for line in lines if line.strip()]
        return list(reversed(entries))[:limit]

    @contextmanager
    def track(
        self, cost: float | None = None, *, run_id: str | None = None
    ) -> Generator[Run, None, None]:
        started = _utc_now()
        run = Run(
            run_id=run_id or str(uuid.uuid4()),
            started_at=started.isoformat(),
            started_at_unix=round(started.timestamp(), 6),
            cost=cost,
        )
        start_time = time.monotonic()
        try:
            yield run
            run.status = "completed"
        except Exception:
            run.status = "failed"
            raise
        finally:
            run.duration_seconds = round(time.monotonic() - start_time, 6)
            self._save(run)
