"""Minimal Milestone 7 LangGraph workflow assistant (with SQLite checkpointing + self-critique)
and user-controlled long-term memory with source, confidence, deduplication, and provenance."""

from __future__ import annotations

import base64
import json
import random
import re
import sqlite3
import uuid
from collections.abc import AsyncIterator, Iterator, Sequence
from pathlib import Path
from typing import Any, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
    get_checkpoint_metadata,
)
from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from assistant.db.models import MemoryFactRow, utc_now
from assistant.errors import NotFoundError
from assistant.jobs.feed import LiveProgressFeed
from assistant.llm.gateway import LLMGateway
from assistant.services.records import TaskService


def _pack_typed(tag: str, raw: bytes) -> bytes:
    return json.dumps({"tag": tag, "b64": base64.b64encode(raw).decode("ascii")}).encode("utf-8")


def _unpack_typed(blob: bytes) -> tuple[str, bytes]:
    data = json.loads(blob.decode("utf-8"))
    return str(data["tag"]), base64.b64decode(data["b64"])


class SQLiteCheckpointSaver(BaseCheckpointSaver[str]):
    """Minimal durable LangGraph checkpointer backed by `langgraph_checkpoints` & `langgraph_writes`."""

    def __init__(self, db_path: Path | str) -> None:
        super().__init__()
        self._db_path = str(Path(db_path).resolve())

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self._db_path, timeout=30.0)

    def get_next_version(self, current: str | None, channel: None) -> str:
        cur = 0 if current is None else int(str(current).split(".")[0])
        return f"{cur + 1:032}.{random.random():016}"

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        thread_id = config["configurable"]["thread_id"]
        checkpoint_ns = config["configurable"].get("checkpoint_ns", "")
        checkpoint_id = get_checkpoint_id(config)

        conn = self._conn()
        try:
            if checkpoint_id:
                row = conn.execute(
                    "SELECT checkpoint_id, parent_checkpoint_id, checkpoint_blob, metadata_blob "
                    "FROM langgraph_checkpoints WHERE thread_id=? AND checkpoint_ns=? AND checkpoint_id=?",
                    (thread_id, checkpoint_ns, checkpoint_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT checkpoint_id, parent_checkpoint_id, checkpoint_blob, metadata_blob "
                    "FROM langgraph_checkpoints WHERE thread_id=? AND checkpoint_ns=? "
                    "ORDER BY checkpoint_id DESC LIMIT 1",
                    (thread_id, checkpoint_ns),
                ).fetchone()
            if not row:
                return None
            cid, parent_id, cp_blob, meta_blob = row
            writes_rows = conn.execute(
                "SELECT task_id, channel, value_blob FROM langgraph_writes "
                "WHERE thread_id=? AND checkpoint_ns=? AND checkpoint_id=? ORDER BY idx",
                (thread_id, checkpoint_ns, cid),
            ).fetchall()
        finally:
            conn.close()

        checkpoint: Checkpoint = self.serde.loads_typed(_unpack_typed(cp_blob))
        metadata: CheckpointMetadata = self.serde.loads_typed(_unpack_typed(meta_blob))
        pending = [
            (task_id, channel, self.serde.loads_typed(_unpack_typed(val_blob)))
            for task_id, channel, val_blob in writes_rows
        ]
        return CheckpointTuple(
            config={
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": checkpoint_ns,
                    "checkpoint_id": cid,
                }
            },
            checkpoint=checkpoint,
            metadata=metadata,
            parent_config=(
                {
                    "configurable": {
                        "thread_id": thread_id,
                        "checkpoint_ns": checkpoint_ns,
                        "checkpoint_id": parent_id,
                    }
                }
                if parent_id
                else None
            ),
            pending_writes=pending,
        )

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        thread_id = config["configurable"]["thread_id"] if config else None
        checkpoint_ns = config["configurable"].get("checkpoint_ns", "") if config else None
        before_id = get_checkpoint_id(before) if before else None

        sql = (
            "SELECT thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, "
            "checkpoint_blob, metadata_blob FROM langgraph_checkpoints WHERE 1=1"
        )
        params: list[Any] = []
        if thread_id is not None:
            sql += " AND thread_id=?"
            params.append(thread_id)
        if checkpoint_ns is not None:
            sql += " AND checkpoint_ns=?"
            params.append(checkpoint_ns)
        if before_id:
            sql += " AND checkpoint_id < ?"
            params.append(before_id)
        sql += " ORDER BY checkpoint_id DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)

        conn = self._conn()
        try:
            rows = conn.execute(sql, params).fetchall()
        finally:
            conn.close()

        for tid, ns, cid, parent_id, cp_blob, meta_blob in rows:
            checkpoint: Checkpoint = self.serde.loads_typed(_unpack_typed(cp_blob))
            metadata: CheckpointMetadata = self.serde.loads_typed(_unpack_typed(meta_blob))
            if filter and not all(metadata.get(k) == v for k, v in filter.items()):
                continue
            yield CheckpointTuple(
                config={
                    "configurable": {
                        "thread_id": tid,
                        "checkpoint_ns": ns,
                        "checkpoint_id": cid,
                    }
                },
                checkpoint=checkpoint,
                metadata=metadata,
                parent_config=(
                    {
                        "configurable": {
                            "thread_id": tid,
                            "checkpoint_ns": ns,
                            "checkpoint_id": parent_id,
                        }
                    }
                    if parent_id
                    else None
                ),
                pending_writes=[],
            )

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        thread_id = config["configurable"]["thread_id"]
        checkpoint_ns = config["configurable"].get("checkpoint_ns", "")
        parent_id = config["configurable"].get("checkpoint_id")

        cp_tag, cp_bytes = self.serde.dumps_typed(checkpoint)
        meta_tag, meta_bytes = self.serde.dumps_typed(get_checkpoint_metadata(config, metadata))

        conn = self._conn()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO langgraph_checkpoints "
                "(thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, type_tag, "
                "checkpoint_blob, metadata_blob, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    thread_id,
                    checkpoint_ns,
                    checkpoint["id"],
                    parent_id,
                    cp_tag,
                    _pack_typed(cp_tag, cp_bytes),
                    _pack_typed(meta_tag, meta_bytes),
                    utc_now().isoformat(),
                ),
            )
            conn.commit()
        finally:
            conn.close()

        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint["id"],
            }
        }

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        thread_id = config["configurable"]["thread_id"]
        checkpoint_ns = config["configurable"].get("checkpoint_ns", "")
        checkpoint_id = config["configurable"]["checkpoint_id"]

        conn = self._conn()
        try:
            for idx, (channel, val) in enumerate(writes):
                mapped_idx = WRITES_IDX_MAP.get(channel, idx)
                tag, raw = self.serde.dumps_typed(val)
                conn.execute(
                    "INSERT OR IGNORE INTO langgraph_writes "
                    "(thread_id, checkpoint_ns, checkpoint_id, task_id, idx, channel, type_tag, value_blob) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        thread_id,
                        checkpoint_ns,
                        checkpoint_id,
                        task_id,
                        mapped_idx,
                        channel,
                        tag,
                        _pack_typed(tag, raw),
                    ),
                )
            conn.commit()
        finally:
            conn.close()

    def delete_thread(self, thread_id: str) -> None:
        conn = self._conn()
        try:
            conn.execute("DELETE FROM langgraph_writes WHERE thread_id=?", (thread_id,))
            conn.execute("DELETE FROM langgraph_checkpoints WHERE thread_id=?", (thread_id,))
            conn.commit()
        finally:
            conn.close()

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        return self.get_tuple(config)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        for item in self.list(config, filter=filter, before=before, limit=limit):
            yield item

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return self.put(config, checkpoint, metadata, new_versions)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        self.put_writes(config, writes, task_id, task_path)

    async def adelete_thread(self, thread_id: str) -> None:
        self.delete_thread(thread_id)


class _MeetingState(TypedDict):
    thread_id: str
    transcript: str
    model_id: str | None
    summary: str
    speakers: list[str]
    action_items: list[dict[str, str]]
    critique_notes: str
    needs_revision: bool
    revisions: int
    created_tasks: list[dict[str, Any]]
    skipped_duplicates: list[str]
    model_used: str


def _parse_meeting_output(raw_text: str, transcript: str) -> dict[str, Any]:
    """Parse JSON from the LLM or cleanly fall back to deterministic transcript extraction."""
    match = re.search(r"\{.*\}", raw_text, flags=re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(0))
            if isinstance(data, dict) and ("summary" in data or "action_items" in data):
                items = [
                    {
                        "title": str(it.get("title", "")).strip(),
                        "owner": str(it.get("owner", "Unassigned")).strip() or "Unassigned",
                    }
                    for it in data.get("action_items", [])
                    if isinstance(it, dict) and str(it.get("title", "")).strip()
                ]
                return {
                    "summary": str(data.get("summary", "")).strip(),
                    "speakers": [str(s).strip() for s in data.get("speakers", []) if str(s).strip()],
                    "action_items": items,
                }
        except json.JSONDecodeError:
            pass

    speakers: list[str] = []
    actions: list[dict[str, str]] = []
    for line in transcript.splitlines():
        clean = line.strip()
        if not clean:
            continue
        sp_match = re.match(r"^([A-Z][A-Za-z0-9 _-]{1,30}):\s*(.+)$", clean)
        speaker = "Unassigned"
        utterance = clean
        if sp_match:
            speaker = sp_match.group(1).strip()
            utterance = sp_match.group(2).strip()
            if speaker not in speakers:
                speakers.append(speaker)
        if any(
            kw in utterance.lower()
            for kw in ("action:", "todo:", "will ", "send ", "prepare ", "review ", "follow up")
        ):
            title = re.sub(r"^(action|todo)\s*:\s*", "", utterance, flags=re.IGNORECASE).strip()
            actions.append({"title": title[:180], "owner": speaker})

    first_line = next((ln.strip() for ln in transcript.splitlines() if ln.strip()), "")
    return {
        "summary": first_line[:240] or "Meeting analyzed.",
        "speakers": speakers,
        "action_items": actions,
    }


class MeetingAnalyzerService:
    """Durable LangGraph Meeting Notes Analyzer: Extract -> Critique (max 1) -> Idempotent Tasks."""

    def __init__(
        self,
        db_path: Path | str,
        gateway: LLMGateway,
        task_service: TaskService,
        feed: LiveProgressFeed | None = None,
    ) -> None:
        self._gateway = gateway
        self._tasks = task_service
        self._feed = feed
        self._checkpointer = SQLiteCheckpointSaver(db_path)
        self._graph = self._build_graph()

    def _build_graph(self) -> Any:
        async def extract_node(state: _MeetingState) -> dict[str, Any]:
            if self._feed:
                self._feed.publish(
                    "workflow",
                    state["thread_id"],
                    "extract",
                    detail={"revision": state["revisions"]},
                )
            notes_hint = (
                f"\nRevision feedback to fix: {state['critique_notes']}"
                if state["critique_notes"]
                else ""
            )
            messages = [
                SystemMessage(
                    content=(
                        "Analyze the meeting transcript and respond ONLY with valid JSON: "
                        '{"summary": "...", "speakers": ["..."], '
                        '"action_items": [{"title": "...", "owner": "..."}]}.'
                        + notes_hint
                    )
                ),
                HumanMessage(content=state["transcript"]),
            ]
            res = await self._gateway.invoke(
                messages,
                assistant_name="workflow:meeting",
                model_id=state["model_id"],
                reason="workflow:meeting_extract",
            )
            parsed = _parse_meeting_output(str(res.message.content or ""), state["transcript"])
            return {
                "summary": parsed["summary"],
                "speakers": parsed["speakers"],
                "action_items": parsed["action_items"],
                "model_used": res.model_id,
                "needs_revision": False,
            }

        async def critique_node(state: _MeetingState) -> dict[str, Any]:
            if self._feed:
                self._feed.publish(
                    "workflow",
                    state["thread_id"],
                    "critique",
                    detail={"revision": state["revisions"]},
                )
            issues: list[str] = []
            if not state["summary"].strip():
                issues.append("Summary is empty.")
            for item in state["action_items"]:
                if not item.get("owner") or item["owner"] == "Unassigned":
                    issues.append(f"Action item '{item.get('title', '')}' is missing a clear owner.")

            if issues and state["revisions"] < 1:
                return {
                    "needs_revision": True,
                    "revisions": state["revisions"] + 1,
                    "critique_notes": " ".join(issues),
                }
            return {
                "needs_revision": False,
                "critique_notes": " ".join(issues) if issues else "Approved",
            }

        def route_after_critique(state: _MeetingState) -> str:
            return "extract" if state["needs_revision"] else "create_tasks"

        async def create_tasks_node(state: _MeetingState) -> dict[str, Any]:
            existing = await self._tasks.list()
            existing_titles = {t["title"].strip().lower() for t in existing}
            created: list[dict[str, Any]] = []
            skipped: list[str] = []

            for item in state["action_items"]:
                title = item["title"].strip()
                if not title:
                    continue
                if title.lower() in existing_titles:
                    skipped.append(title)
                    continue
                task = await self._tasks.create(
                    title=title,
                    description=f"Owner: {item.get('owner', 'Unassigned')} (thread {state['thread_id']})",
                    status="open",
                    priority=2,
                    changed_by="workflow:meeting",
                )
                existing_titles.add(title.lower())
                created.append(task)

            if self._feed:
                self._feed.publish(
                    "workflow",
                    state["thread_id"],
                    "completed",
                    detail={
                        "created_tasks": len(created),
                        "skipped_duplicates": len(skipped),
                    },
                )
            return {"created_tasks": created, "skipped_duplicates": skipped}

        graph = StateGraph(_MeetingState)
        graph.add_node("extract", extract_node)
        graph.add_node("critique", critique_node)
        graph.add_node("create_tasks", create_tasks_node)
        graph.add_edge(START, "extract")
        graph.add_edge("extract", "critique")
        graph.add_conditional_edges(
            "critique",
            route_after_critique,
            {"extract": "extract", "create_tasks": "create_tasks"},
        )
        graph.add_edge("create_tasks", END)
        return graph.compile(checkpointer=self._checkpointer)

    async def analyze(
        self,
        *,
        transcript: str,
        thread_id: str | None = None,
        model_id: str | None = None,
    ) -> dict[str, Any]:
        """Run the durable meeting analyzer graph and return extracted insights + created tasks."""
        tid = (thread_id or "").strip() or f"meeting-{uuid.uuid4().hex[:10]}"
        final = await self._graph.ainvoke(
            {
                "thread_id": tid,
                "transcript": transcript,
                "model_id": model_id,
                "summary": "",
                "speakers": [],
                "action_items": [],
                "critique_notes": "",
                "needs_revision": False,
                "revisions": 0,
                "created_tasks": [],
                "skipped_duplicates": [],
                "model_used": "",
            },
            config={"configurable": {"thread_id": tid}},
        )
        return {
            "thread_id": tid,
            "summary": final["summary"],
            "speakers": final["speakers"],
            "action_items": final["action_items"],
            "critique_notes": final["critique_notes"],
            "revisions": final["revisions"],
            "created_tasks": final["created_tasks"],
            "skipped_duplicates": final["skipped_duplicates"],
            "model_used": final["model_used"],
        }

    async def get_run_history(self, thread_id: str) -> dict[str, Any]:
        """Inspect persisted LangGraph checkpoints for a thread (survives server restarts)."""
        snapshots: list[dict[str, Any]] = []
        async for state in self._graph.aget_state_history({"configurable": {"thread_id": thread_id}}):
            cfg = state.config.get("configurable", {})
            parent_cfg = (state.parent_config or {}).get("configurable", {})
            vals = dict(state.values or {})
            snapshots.append(
                {
                    "checkpoint_id": cfg.get("checkpoint_id"),
                    "parent_checkpoint_id": parent_cfg.get("checkpoint_id"),
                    "step": (state.metadata or {}).get("step"),
                    "next": list(state.next),
                    "summary": vals.get("summary", ""),
                    "revisions": vals.get("revisions", 0),
                    "action_items": vals.get("action_items", []),
                    "created_tasks": [t["id"] for t in vals.get("created_tasks", [])],
                }
            )
        if not snapshots:
            raise NotFoundError("workflow_run", thread_id)
        return {"thread_id": thread_id, "checkpoints": snapshots}


class MemoryControlService:
    """User-controlled M7 long-term memory with provenance, deduplication, conflict detection, and deletion."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    async def remember(
        self,
        *,
        subject: str,
        fact_text: str,
        source: str = "user",
        confidence: float = 0.9,
    ) -> dict[str, Any]:
        clean_subj = subject.strip()
        clean_fact = fact_text.strip()
        now = utc_now()

        async with self._sessions() as sess:
            rows = (
                await sess.execute(
                    select(MemoryFactRow).where(MemoryFactRow.deleted_at.is_(None))
                )
            ).scalars().all()

            same_subj = [r for r in rows if r.subject.strip().lower() == clean_subj.lower()]
            for existing in same_subj:
                if existing.fact_text.strip().lower() == clean_fact.lower():
                    existing.confidence = max(existing.confidence, confidence)
                    existing.source = source
                    existing.version += 1
                    existing.updated_at = now
                    await sess.commit()
                    return {
                        "action": "deduplicated",
                        "fact": {
                            "id": existing.id,
                            "subject": existing.subject,
                            "fact_text": existing.fact_text,
                            "source": existing.source,
                            "confidence": existing.confidence,
                            "version": existing.version,
                        },
                        "conflicts": [],
                    }

            conflicts = [
                {"id": r.id, "fact_text": r.fact_text, "source": r.source}
                for r in same_subj
            ]
            row = MemoryFactRow(
                id=str(uuid.uuid4()),
                version=1,
                subject=clean_subj,
                fact_text=clean_fact,
                source=source,
                confidence=confidence,
                created_at=now,
                updated_at=now,
            )
            sess.add(row)
            await sess.commit()
            return {
                "action": "stored_with_conflict" if conflicts else "created",
                "fact": {
                    "id": row.id,
                    "subject": row.subject,
                    "fact_text": row.fact_text,
                    "source": row.source,
                    "confidence": row.confidence,
                    "version": row.version,
                },
                "conflicts": conflicts,
            }

    async def explain(self, fact_id: str) -> dict[str, Any]:
        """Answer 'Why do you believe this?' with source, confidence, and timestamp."""
        async with self._sessions() as sess:
            row = (
                await sess.execute(
                    select(MemoryFactRow).where(
                        MemoryFactRow.id == fact_id, MemoryFactRow.deleted_at.is_(None)
                    )
                )
            ).scalar_one_or_none()
            if row is None:
                raise NotFoundError("memory_fact", fact_id)
            return {
                "id": row.id,
                "subject": row.subject,
                "fact_text": row.fact_text,
                "source": row.source,
                "confidence": row.confidence,
                "version": row.version,
                "created_at": row.created_at.isoformat(),
                "explanation": (
                    f"Recorded about '{row.subject}' from source '{row.source}' "
                    f"with confidence {row.confidence:.2f} (version {row.version}) "
                    f"on {row.created_at.date().isoformat()}."
                ),
            }

    async def forget(self, fact_id: str) -> dict[str, Any]:
        """Soft-delete a remembered fact under user control."""
        async with self._sessions() as sess:
            row = (
                await sess.execute(
                    select(MemoryFactRow).where(
                        MemoryFactRow.id == fact_id, MemoryFactRow.deleted_at.is_(None)
                    )
                )
            ).scalar_one_or_none()
            if row is None:
                raise NotFoundError("memory_fact", fact_id)
            row.deleted_at = utc_now()
            row.updated_at = row.deleted_at
            await sess.commit()
            return {"deleted": True, "id": fact_id}
