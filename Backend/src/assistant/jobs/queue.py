"""Persistent SQLite priority job queue, concurrency limiter, and missed-job scheduler."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from assistant.config import SettingsManager
from assistant.db.models import BackgroundJobRow, ScheduledJobRow, utc_now
from assistant.errors import NotFoundError
from assistant.jobs.feed import LiveProgressFeed
from assistant.observability import RunTracker
from assistant.services.calendar import _advance_date
from assistant.services.safety import SafetyControlService
from assistant.errors import AssistantError

JobHandler = Callable[[str, dict[str, Any], Callable[[str, int], Awaitable[bool]]], Awaitable[dict[str, Any]]]


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


class JobQueueService:
    """SQLite-persisted priority queue with exponential backoff retries & dead-lettering."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings_manager: SettingsManager,
        feed: LiveProgressFeed,
        tracker: RunTracker,
    ) -> None:
        self._sessions = session_factory
        self._settings = settings_manager
        self._feed = feed
        self._tracker = tracker
        self._handlers: dict[str, JobHandler] = {}
        self._register_defaults()

    def _register_defaults(self) -> None:
        async def _reminder(_jid: str, payload: dict[str, Any], _step: Any) -> dict[str, Any]:
            return {"delivered_reminder": payload.get("message", "Reminder due")}

        async def _briefing(_jid: str, payload: dict[str, Any], _step: Any) -> dict[str, Any]:
            return {"briefing_generated": True, "merged_count": payload.get("merged_count", 1)}

        async def _import_doc(job_id: str, payload: dict[str, Any], step: Any) -> dict[str, Any]:
            chunks = int(payload.get("steps", 4))
            for i in range(1, chunks + 1):
                should_continue = await step(job_id, int((i / chunks) * 100))
                if not should_continue:
                    return {"cancelled_at_step": i}
                await asyncio.sleep(float(payload.get("step_delay", 0.02)))
            return {"imported": payload.get("path", "document"), "steps_completed": chunks}

        self._handlers["reminder"] = _reminder
        self._handlers["daily_briefing"] = _briefing
        self._handlers["import_document"] = _import_doc

    def register_handler(self, job_type: str, handler: JobHandler) -> None:
        self._handlers[job_type] = handler

    @staticmethod
    def _to_dict(r: BackgroundJobRow) -> dict[str, Any]:
        return {
            "id": r.id,
            "job_type": r.job_type,
            "payload": json.loads(r.payload_json),
            "priority": r.priority,
            "status": r.status,
            "attempts": r.attempts,
            "max_attempts": r.max_attempts,
            "backoff_seconds": r.backoff_seconds,
            "run_after": _utc(r.run_after).isoformat(),
            "progress_pct": r.progress_pct,
            "result": json.loads(r.result_json) if r.result_json else None,
            "last_error": r.last_error,
        }

    async def recover_interrupted(self) -> int:
        """Reset any jobs left in 'running' state after an unclean restart."""
        async with self._sessions() as sess:
            res = await sess.execute(
                update(BackgroundJobRow)
                .where(BackgroundJobRow.status == "running")
                .values(status="pending", updated_at=utc_now())
            )
            await sess.commit()
            return int(res.rowcount or 0)

    async def enqueue(
        self,
        job_type: str,
        payload: dict[str, Any] | None = None,
        *,
        priority: int = 5,
        max_attempts: int = 3,
        backoff_seconds: float = 1.0,
        run_after: datetime | None = None,
    ) -> dict[str, Any]:
        await SafetyControlService(self._sessions).require(action=f"job:{job_type}", payload=payload or {})
        now = utc_now()
        row = BackgroundJobRow(
            id=str(uuid.uuid4()),
            job_type=job_type,
            payload_json=json.dumps(payload or {}, default=str),
            priority=priority,
            status="pending",
            attempts=0,
            max_attempts=max_attempts,
            backoff_seconds=backoff_seconds,
            run_after=_utc(run_after) if run_after else now,
            progress_pct=0,
            created_at=now,
            updated_at=now,
        )
        async with self._sessions() as sess:
            sess.add(row)
            await sess.commit()
            data = self._to_dict(row)
        self._feed.publish("job", data["id"], "queued", detail={"job_type": job_type, "priority": priority})
        return data

    async def get_job(self, job_id: str) -> dict[str, Any]:
        async with self._sessions() as sess:
            row = (
                await sess.execute(select(BackgroundJobRow).where(BackgroundJobRow.id == job_id))
            ).scalar_one_or_none()
            if row is None:
                raise NotFoundError("job", job_id)
            return self._to_dict(row)

    async def list_jobs(self, *, status: str | None = None) -> list[dict[str, Any]]:
        async with self._sessions() as sess:
            stmt = select(BackgroundJobRow).order_by(
                BackgroundJobRow.priority.asc(), BackgroundJobRow.created_at.asc()
            )
            if status:
                stmt = stmt.where(BackgroundJobRow.status == status)
            rows = (await sess.execute(stmt)).scalars().all()
            return [self._to_dict(r) for r in rows]

    async def cancel_job(self, job_id: str) -> dict[str, Any]:
        async with self._sessions() as sess:
            row = (
                await sess.execute(select(BackgroundJobRow).where(BackgroundJobRow.id == job_id))
            ).scalar_one_or_none()
            if row is None:
                raise NotFoundError("job", job_id)
            if row.status in {"pending", "running"}:
                row.status = "cancelled"
                row.updated_at = utc_now()
                await sess.commit()
            data = self._to_dict(row)
        self._feed.publish("job", job_id, "cancelled")
        return data

    async def _step_progress(self, job_id: str, pct: int) -> bool:
        async with self._sessions() as sess:
            row = (
                await sess.execute(select(BackgroundJobRow).where(BackgroundJobRow.id == job_id))
            ).scalar_one_or_none()
            if row is None or row.status == "cancelled":
                return False
            row.progress_pct = pct
            row.updated_at = utc_now()
            await sess.commit()
        self._feed.publish("job", job_id, "progress", detail={"progress_pct": pct})
        return True

    async def _execute_one(
        self, job_id: str, sem: asyncio.Semaphore, *, ref_now: datetime | None = None
    ) -> dict[str, Any]:
        async with sem:
            async with self._sessions() as sess:
                row = (
                    await sess.execute(select(BackgroundJobRow).where(BackgroundJobRow.id == job_id))
                ).scalar_one_or_none()
                if row is None or row.status != "pending":
                    return {}
                row.status = "running"
                row.attempts += 1
                row.updated_at = utc_now()
                attempt = row.attempts
                job_type = row.job_type
                payload = json.loads(row.payload_json)
                max_attempts = row.max_attempts
                backoff_base = row.backoff_seconds
                await sess.commit()

            self._feed.publish("job", job_id, "running", detail={"attempt": attempt, "job_type": job_type})
            try:
                with self._tracker.track(run_id=f"job-{job_id}-a{attempt}"):
                    handler = self._handlers.get(job_type)
                    if handler is None:
                        raise RuntimeError(f"Unknown job handler: '{job_type}'")
                    await SafetyControlService(self._sessions).require(action=f"job.execute:{job_type}", payload={"job_id": job_id, **payload})
                    result = await handler(job_id, payload, self._step_progress)
            except Exception as exc:
                async with self._sessions() as sess:
                    row = (
                        await sess.execute(select(BackgroundJobRow).where(BackgroundJobRow.id == job_id))
                    ).scalar_one()
                    row.last_error = str(exc)
                    row.updated_at = utc_now()
                    if isinstance(exc, AssistantError) and exc.code in {"access_denied", "approval_required", "dry_run", "conflict"}:
                        row.status = "blocked"
                        row.result_json = json.dumps({"code": exc.code, "details": exc.details})
                    elif row.attempts >= max_attempts:
                        row.status = "dead_letter"
                        self._feed.publish("job", job_id, "dead_letter", detail={"error": str(exc)})
                    else:
                        delay = backoff_base * (2 ** (row.attempts - 1))
                        base_ts = ref_now or utc_now()
                        row.status = "pending"
                        row.run_after = base_ts + timedelta(seconds=delay)
                        self._feed.publish(
                            "job",
                            job_id,
                            "retrying",
                            detail={"attempt": row.attempts, "delay_seconds": delay},
                        )
                    await sess.commit()
                    return self._to_dict(row)

            async with self._sessions() as sess:
                row = (
                    await sess.execute(select(BackgroundJobRow).where(BackgroundJobRow.id == job_id))
                ).scalar_one()
                if row.status == "cancelled":
                    self._feed.publish("job", job_id, "cancelled")
                    return self._to_dict(row)
                row.status = "succeeded"
                row.progress_pct = 100
                row.result_json = json.dumps(result, default=str)
                row.updated_at = utc_now()
                await sess.commit()
                self._feed.publish("job", job_id, "succeeded", detail={"result": result})
                return self._to_dict(row)

    async def run_pending_once(self, *, as_of: datetime | None = None) -> list[dict[str, Any]]:
        """Run all due pending jobs respecting priority order and max_concurrent_jobs."""
        now = _utc(as_of) if as_of else utc_now()
        async with self._sessions() as sess:
            rows = (
                await sess.execute(
                    select(BackgroundJobRow)
                    .where(
                        BackgroundJobRow.status == "pending",
                        BackgroundJobRow.run_after <= now,
                    )
                    .order_by(BackgroundJobRow.priority.asc(), BackgroundJobRow.created_at.asc())
                )
            ).scalars().all()
            ids = [r.id for r in rows]

        if not ids:
            return []
        sem = asyncio.Semaphore(self._settings.current.max_concurrent_jobs)
        results = await asyncio.gather(*(self._execute_one(jid, sem, ref_now=now) for jid in ids))
        return [r for r in results if r]


class SchedulerService:
    """One-off and repeating jobs (reminders, daily briefing) with missed-run policies."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        queue: JobQueueService,
        feed: LiveProgressFeed,
    ) -> None:
        self._sessions = session_factory
        self._queue = queue
        self._feed = feed

    @staticmethod
    def _to_dict(r: ScheduledJobRow) -> dict[str, Any]:
        return {
            "id": r.id,
            "name": r.name,
            "job_type": r.job_type,
            "payload": json.loads(r.payload_json),
            "timezone": r.timezone,
            "freq": r.freq,
            "interval": r.interval,
            "missed_policy": r.missed_policy,
            "next_run_at": _utc(r.next_run_at).isoformat(),
            "last_run_at": _utc(r.last_run_at).isoformat() if r.last_run_at else None,
            "is_active": r.is_active,
        }

    async def create_schedule(
        self,
        *,
        name: str,
        job_type: str,
        payload: dict[str, Any] | None = None,
        timezone_name: str = "UTC",
        freq: str = "once",
        interval: int = 1,
        missed_policy: str = "run_late",
        next_run_at: datetime,
    ) -> dict[str, Any]:
        try:
            tz = ZoneInfo(timezone_name)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unknown IANA timezone: '{timezone_name}'") from exc

        local_next = next_run_at.replace(tzinfo=tz) if next_run_at.tzinfo is None else next_run_at
        row = ScheduledJobRow(
            id=str(uuid.uuid4()),
            name=name,
            job_type=job_type,
            payload_json=json.dumps(payload or {}, default=str),
            timezone=timezone_name,
            freq=freq,
            interval=interval,
            missed_policy=missed_policy,
            next_run_at=local_next.astimezone(timezone.utc),
            is_active=True,
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        async with self._sessions() as sess:
            sess.add(row)
            await sess.commit()
            return self._to_dict(row)

    async def list_schedules(self) -> list[dict[str, Any]]:
        async with self._sessions() as sess:
            rows = (
                await sess.execute(
                    select(ScheduledJobRow).order_by(ScheduledJobRow.next_run_at.asc())
                )
            ).scalars().all()
            return [self._to_dict(r) for r in rows]

    async def update_schedule(self, schedule_id: str, **updates: Any) -> dict[str, Any]:
        async with self._sessions() as sess:
            row = (await sess.execute(select(ScheduledJobRow).where(ScheduledJobRow.id == schedule_id))).scalar_one_or_none()
            if row is None:
                raise NotFoundError("schedule", schedule_id)
            updates = dict(updates)
            if updates.get("timezone"):
                try:
                    ZoneInfo(updates["timezone"])
                except ZoneInfoNotFoundError as exc:
                    raise ValueError(f"Unknown IANA timezone: '{updates['timezone']}'") from exc
            if updates.get("next_run_at") is not None:
                dt = updates["next_run_at"]
                tz = ZoneInfo(updates.get("timezone", row.timezone))
                local_dt = dt.replace(tzinfo=tz) if dt.tzinfo is None else dt
                row.next_run_at = local_dt.astimezone(timezone.utc)
                updates.pop("next_run_at")
            if updates.get("payload") is not None:
                row.payload_json = json.dumps(updates.pop("payload"), default=str)
            for name, value in updates.items():
                if hasattr(row, name):
                    setattr(row, name, value)
            row.updated_at = utc_now()
            await sess.commit()
            return self._to_dict(row)

    async def tick(self, *, as_of: datetime | None = None) -> dict[str, Any]:
        """Evaluate due/missed schedules using each schedule's timezone & missed_policy."""
        now = _utc(as_of) if as_of else utc_now()
        enqueued: list[dict[str, Any]] = []
        dropped = 0
        merged = 0

        async with self._sessions() as sess:
            rows = (
                await sess.execute(
                    select(ScheduledJobRow).where(
                        ScheduledJobRow.is_active.is_(True),
                        ScheduledJobRow.next_run_at <= now,
                    )
                )
            ).scalars().all()

            for row in rows:
                tz = ZoneInfo(row.timezone)
                payload = json.loads(row.payload_json)

                if row.freq == "once":
                    is_late = (now - _utc(row.next_run_at)) > timedelta(seconds=60)
                    if is_late and row.missed_policy == "drop":
                        dropped += 1
                    else:
                        enqueued.append(
                            await self._queue.enqueue(row.job_type, payload, priority=2)
                        )
                    row.last_run_at = now
                    row.is_active = False
                    row.updated_at = now
                    continue

                # Collect all due occurrences preserving local wall-clock time across DST
                local_cursor = _utc(row.next_run_at).astimezone(tz)
                local_time = local_cursor.timetz().replace(tzinfo=None)
                cur_date = local_cursor.date()
                due_slots: list[datetime] = []

                while len(due_slots) < 100:
                    slot = datetime.combine(cur_date, local_time, tzinfo=tz).astimezone(timezone.utc)
                    if slot > now:
                        next_future = slot
                        break
                    due_slots.append(slot)
                    cur_date = _advance_date(cur_date, row.freq, row.interval)
                else:
                    next_future = datetime.combine(cur_date, local_time, tzinfo=tz).astimezone(timezone.utc)

                if row.missed_policy == "run_late":
                    for slot in due_slots:
                        enqueued.append(
                            await self._queue.enqueue(
                                row.job_type, {**payload, "scheduled_for": slot.isoformat()}
                            )
                        )
                elif row.missed_policy == "merge":
                    merged += max(len(due_slots) - 1, 0)
                    enqueued.append(
                        await self._queue.enqueue(
                            row.job_type,
                            {**payload, "merged_count": len(due_slots), "as_of": now.isoformat()},
                        )
                    )
                elif row.missed_policy == "drop":
                    for slot in due_slots:
                        if (now - slot) <= timedelta(seconds=60):
                            enqueued.append(await self._queue.enqueue(row.job_type, payload))
                        else:
                            dropped += 1

                row.last_run_at = now
                row.next_run_at = next_future
                row.updated_at = now

            await sess.commit()

        self._feed.publish(
            "scheduler",
            "tick",
            "completed",
            detail={"enqueued": len(enqueued), "dropped": dropped, "merged": merged},
        )
        return {"enqueued_count": len(enqueued), "dropped": dropped, "merged": merged, "jobs": enqueued}
