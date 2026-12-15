"""Local-only per-run observability system."""

from __future__ import annotations

import json
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from assistant.core.logging import SecretScrubber
from assistant.core.models import RunStatus, utc_now


@dataclass
class ObservabilityEvent:
    """Single structured observability event belonging to a run."""

    run_id: str
    component: str
    action: str
    status: RunStatus
    timestamp: str
    timestamp_unix: float
    duration_ms: float | None = None
    cost_usd: float | None = None
    parent_run_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "run_id": self.run_id,
            "parent_run_id": self.parent_run_id,
            "timestamp": self.timestamp,
            "timestamp_unix": self.timestamp_unix,
            "component": self.component,
            "action": self.action,
            "status": self.status.value,
            "duration_ms": self.duration_ms,
            "cost_usd": self.cost_usd,
            "metadata": self.metadata,
        }
        return payload


class RunScope:
    """Active run context that records events and finalizes run summary."""

    def __init__(
        self,
        system: ObservabilitySystem,
        *,
        run_id: str,
        component: str,
        action: str,
        parent_run_id: str | None = None,
        run_dir: Path,
    ) -> None:
        self._system = system
        self.run_id = run_id
        self.component = component
        self.action = action
        self.parent_run_id = parent_run_id
        self.run_dir = run_dir
        self._started_at: datetime = utc_now()
        self._start_perf: float = time.perf_counter()
        self._total_cost_usd: float = 0.0
        self._event_count: int = 0
        self.status: RunStatus = RunStatus.RUNNING
        self._error_message: str | None = None

    def record(
        self,
        action: str,
        *,
        component: str | None = None,
        status: RunStatus = RunStatus.SUCCEEDED,
        duration_ms: float | None = None,
        cost_usd: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ObservabilityEvent:
        if cost_usd is not None:
            self._total_cost_usd += float(cost_usd)

        now = utc_now()
        cleaned_meta = self._system.scrubber.scrub_value(metadata or {})
        event = ObservabilityEvent(
            run_id=self.run_id,
            parent_run_id=self.parent_run_id,
            timestamp=now.isoformat(),
            timestamp_unix=round(now.timestamp(), 6),
            component=component or self.component,
            action=action,
            status=status,
            duration_ms=round(duration_ms, 3) if duration_ms is not None else None,
            cost_usd=round(cost_usd, 8) if cost_usd is not None else None,
            metadata=cleaned_meta,
        )
        events_path = self.run_dir / "events.jsonl"
        with events_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event.to_dict(), ensure_ascii=False) + "\n")
        self._event_count += 1
        return event

    def mark_failed(self, exc: BaseException) -> None:
        self.status = RunStatus.FAILED
        self._error_message = self._system.scrubber.scrub_text(
            f"{type(exc).__name__}: {exc}"
        )

    def finalize(self) -> dict[str, Any]:
        if self.status == RunStatus.RUNNING:
            self.status = RunStatus.SUCCEEDED
        total_ms = round((time.perf_counter() - self._start_perf) * 1000.0, 3)
        finished_at = utc_now()
        summary: dict[str, Any] = {
            "run_id": self.run_id,
            "parent_run_id": self.parent_run_id,
            "component": self.component,
            "action": self.action,
            "status": self.status.value,
            "started_at": self._started_at.isoformat(),
            "started_at_unix": round(self._started_at.timestamp(), 6),
            "finished_at": finished_at.isoformat(),
            "finished_at_unix": round(finished_at.timestamp(), 6),
            "duration_ms": total_ms,
            "total_cost_usd": round(self._total_cost_usd, 8),
            "event_count": self._event_count,
            "error": self._error_message,
        }
        summary_path = self.run_dir / "summary.json"
        summary_path.write_text(
            json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        return summary


class ObservabilitySystem:
    """Global local-only observability component writing structured per-run records."""

    def __init__(
        self,
        observability_dir: Path,
        *,
        scrubber: SecretScrubber | None = None,
    ) -> None:
        self._root = observability_dir.expanduser().resolve()
        self._root.mkdir(parents=True, exist_ok=True)
        self.scrubber = scrubber or SecretScrubber()

    @property
    def root_dir(self) -> Path:
        return self._root

    @contextmanager
    def start_run(
        self,
        component: str,
        action: str,
        *,
        run_id: str | None = None,
        parent_run_id: str | None = None,
    ) -> Iterator[RunScope]:
        """Start a tracked run, automatically recording start, finish, duration, and errors."""
        active_run_id = run_id or str(uuid.uuid4())
        date_folder = utc_now().strftime("%Y-%m-%d")
        run_dir = self._root / date_folder / active_run_id
        run_dir.mkdir(parents=True, exist_ok=True)

        # Pointer for newcomers to locate the latest run quickly
        (self._root / "latest_run.txt").write_text(
            f"{active_run_id}\n{run_dir}\n", encoding="utf-8"
        )

        scope = RunScope(
            self,
            run_id=active_run_id,
            component=component,
            action=action,
            parent_run_id=parent_run_id,
            run_dir=run_dir,
        )
        scope.record("run.started", status=RunStatus.RUNNING)
        try:
            yield scope
        except BaseException as exc:
            scope.mark_failed(exc)
            scope.record(
                "run.failed",
                status=RunStatus.FAILED,
                duration_ms=(time.perf_counter() - scope._start_perf) * 1000.0,
                metadata={"error": f"{type(exc).__name__}: {exc}"},
            )
            scope.finalize()
            raise
        else:
            scope.record(
                "run.completed",
                status=RunStatus.SUCCEEDED,
                duration_ms=(time.perf_counter() - scope._start_perf) * 1000.0,
            )
            scope.finalize()

    def find_run_dir(self, run_id: str) -> Path | None:
        """Locate the folder for a given run_id across date partitions."""
        if not self._root.exists():
            return None
        for date_dir in sorted(self._root.iterdir(), reverse=True):
            if not date_dir.is_dir():
                continue
            candidate = date_dir / run_id
            if candidate.is_dir():
                return candidate
        return None

    def load_run(self, run_id: str) -> dict[str, Any] | None:
        """Load summary and all events for a run_id."""
        run_dir = self.find_run_dir(run_id)
        if run_dir is None:
            return None
        summary_path = run_dir / "summary.json"
        events_path = run_dir / "events.jsonl"
        summary = (
            json.loads(summary_path.read_text(encoding="utf-8"))
            if summary_path.exists()
            else {}
        )
        events: list[dict[str, Any]] = []
        if events_path.exists():
            for line in events_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    events.append(json.loads(line))
        return {"run_dir": str(run_dir), "summary": summary, "events": events}

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        """List recent run summaries newest-first."""
        summaries: list[dict[str, Any]] = []
        if not self._root.exists():
            return summaries
        for date_dir in sorted(self._root.iterdir(), reverse=True):
            if not date_dir.is_dir():
                continue
            for run_dir in date_dir.iterdir():
                summary_path = run_dir / "summary.json"
                if summary_path.exists():
                    summaries.append(json.loads(summary_path.read_text(encoding="utf-8")))
        summaries.sort(key=lambda s: s.get("started_at", ""), reverse=True)
        return summaries[:limit]
