"""M7 persistent meeting runs, recovery, replay, branching and comparison."""
from __future__ import annotations

import asyncio
import json
import uuid
from collections import Counter
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from assistant.db.models import M7RecordRow, utc_now
from assistant.errors import ConflictError, NotFoundError


class MeetingRunService:
    """Single-process coordinator; each run has its own durable LangGraph thread."""

    def __init__(self, sessions: Any, analyzer: Any) -> None:
        self._sessions = sessions
        self._analyzer = analyzer
        self._active: set[str] = set()
        self._execution_lock = asyncio.Lock()

    async def _write(self, record: dict[str, Any], *, new: bool = False) -> None:
        async with self._sessions() as session:
            row = await session.get(M7RecordRow, record["thread_id"])
            if new and row is not None:
                raise ConflictError("Run ID already exists; resume or replay it explicitly.")
            if row is None:
                row = M7RecordRow(id=record["thread_id"], kind="meeting", owner_id=record["thread_id"], payload="{}")
                session.add(row)
            row.payload = json.dumps(record)
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                if new:
                    raise ConflictError("Run ID already exists; resume or replay it explicitly.") from None
                raise

    async def get(self, run_id: str) -> dict[str, Any]:
        async with self._sessions() as session:
            row = await session.get(M7RecordRow, run_id)
            if row is None or row.kind != "meeting":
                raise NotFoundError("meeting_run", run_id)
            record = json.loads(row.payload)
        if record["status"] == "running" and run_id not in self._active:
            record["status"] = "interrupted"
        return record

    async def list(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (await session.execute(select(M7RecordRow).where(M7RecordRow.kind == "meeting")
                .order_by(M7RecordRow.created_at.desc()).offset(offset).limit(limit))).scalars().all()
        return [await self.get(row.id) for row in rows]

    async def start(self, transcript: str, thread_id: str | None = None, model_id: str | None = None,
                    *, parent: str | None = None, operation: str = "analyze", checkpoint_id: str | None = None) -> dict[str, Any]:
        tid = (thread_id or str(uuid.uuid4())).strip()
        if not tid or len(tid) > 64:
            raise ValueError("Run ID must contain 1 to 64 characters.")
        parent_record = await self.get(parent) if parent else None
        meeting_id = (parent_record.get("meeting_id") or parent) if parent_record else tid
        record = {"thread_id": tid, "meeting_id": meeting_id, "transcript": transcript, "model_id": model_id,
                  "parent_run_id": parent, "operation": operation, "source_checkpoint_id": checkpoint_id,
                  "status": "queued", "created_at": utc_now().isoformat(), "attempts": [], "result": None}
        await self._write(record, new=True)
        return await self._execute(record)

    async def _execute(self, record: dict[str, Any], *, resume: bool = False) -> dict[str, Any]:
        tid = record["thread_id"]
        if tid in self._active:
            raise ConflictError("This run is already executing.")
        self._active.add(tid)
        try:
            async with self._execution_lock:
                record["status"] = "running"
                attempt = {"started_at": utc_now().isoformat(), "operation": "resume" if resume else record["operation"]}
                record["attempts"].append(attempt)
                await self._write(record)
                try:
                    graph = self._analyzer._graph
                    config = {"configurable": {"thread_id": tid}}
                    state = await graph.aget_state(config)
                    if resume and state.values:
                        final = await graph.ainvoke(None, config=config) if state.next else state.values
                        result = {"thread_id": tid, **{k: final.get(k) for k in (
                            "summary", "speakers", "action_items", "critique_notes", "revisions",
                            "created_tasks", "linked_tasks", "skipped_duplicates", "model_used")}}
                    elif record["operation"] == "branch" and record["source_checkpoint_id"]:
                        source = await graph.aget_state({"configurable": {
                            "thread_id": record["parent_run_id"], "checkpoint_id": record["source_checkpoint_id"]}})
                        if not source.values:
                            raise NotFoundError("checkpoint", record["source_checkpoint_id"])
                        values = dict(source.values)
                        changed = record["transcript"] != values.get("transcript") or record["model_id"] != values.get("model_id")
                        if changed:
                            result = await self._analyzer.analyze(transcript=record["transcript"], thread_id=tid, model_id=record["model_id"], meeting_id=record.get("meeting_id", tid))
                        else:
                            values["thread_id"] = tid
                            values["meeting_id"] = record.get("meeting_id", tid)
                            node = {"extract": "__start__", "critique": "extract", "create_tasks": "critique"}.get(
                                source.next[0] if source.next else "", "create_tasks")
                            branch_config = await graph.aupdate_state(config, values, as_node=node)
                            final = await graph.ainvoke(None, config=branch_config)
                            result = {"thread_id": tid, **{k: final.get(k) for k in (
                                "summary", "speakers", "action_items", "critique_notes", "revisions",
                                "created_tasks", "linked_tasks", "skipped_duplicates", "model_used")}}
                    else:
                        result = await self._analyzer.analyze(transcript=record["transcript"], thread_id=tid, model_id=record["model_id"], meeting_id=record.get("meeting_id", tid))
                    record.pop("error_type", None)
                    record.update(status="completed", result=result)
                except BaseException as exc:
                    record.update(status="interrupted" if isinstance(exc, asyncio.CancelledError) else "failed",
                                  error_type=type(exc).__name__)
                    raise
                finally:
                    attempt["finished_at"] = utc_now().isoformat()
                    attempt["elapsed_seconds"] = (datetime.fromisoformat(attempt["finished_at"]) - datetime.fromisoformat(attempt["started_at"])).total_seconds()
                    record["updated_at"] = attempt["finished_at"]
                    await self._write(record)
        except asyncio.CancelledError:
            # Includes cancellation while queued, before an attempt starts.
            record.update(status="interrupted", error_type="CancelledError", updated_at=utc_now().isoformat())
            await self._write(record)
            raise
        finally:
            self._active.discard(tid)
        return {**record["result"], "run": record}

    async def resume(self, run_id: str) -> dict[str, Any]:
        record = await self.get(run_id)
        if record["status"] == "completed":
            return {**record["result"], "run": record}
        return await self._execute(record, resume=True)

    async def replay(self, run_id: str, *, transcript: str | None = None, model_id: str | None = None,
                     checkpoint_id: str | None = None) -> dict[str, Any]:
        record = await self.get(run_id)
        if checkpoint_id:
            state = await self._analyzer._graph.aget_state({"configurable": {"thread_id": run_id, "checkpoint_id": checkpoint_id}})
            if not state.values:
                raise NotFoundError("checkpoint", checkpoint_id)
        return await self.start(transcript if transcript is not None else record["transcript"],
            model_id=model_id if model_id is not None else record["model_id"], parent=run_id,
            operation="branch" if checkpoint_id else "replay", checkpoint_id=checkpoint_id)

    async def compare(self, left: str, right: str) -> dict[str, Any]:
        a, b = await self.get(left), await self.get(right)
        fields = ("summary", "speakers", "action_items", "created_tasks", "model_used")
        return {"left": a, "right": b, "changed_fields": [key for key in fields
            if (a["result"] or {}).get(key) != (b["result"] or {}).get(key)]}

    async def trends(self) -> dict[str, Any]:
        async with self._sessions() as session:
            rows = (await session.execute(select(M7RecordRow).where(M7RecordRow.kind == "meeting"))).scalars().all()
        records = [json.loads(row.payload) for row in rows]
        # Replays are alternate versions, not additional meetings.
        results = [r["result"] for r in records if r["status"] == "completed" and r["parent_run_id"] is None]
        owners = Counter(item.get("owner", "Unassigned") for r in results for item in r["action_items"])
        speakers = Counter(speaker for r in results for speaker in r["speakers"])
        return {"meetings": len(results), "action_items": sum(owners.values()),
                "actions_by_owner": dict(owners), "speaker_meeting_counts": dict(speakers)}
