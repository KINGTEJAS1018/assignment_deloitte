"""Async repository layer hiding SQLAlchemy/SQLite behind clean Python operations."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from assistant.db.models import (
    ConversationRow,
    EntityLinkRow,
    EventRow,
    HookDeliveryRow,
    IdempotencyRecordRow,
    MemoryFactRow,
    MessageRow,
    NoteRow,
    RecordHistoryRow,
    TaskRow,
    WorkflowRow,
    utc_now,
)
from assistant.errors import ConflictError, NotFoundError
from assistant.safety_context import guarded


def _new_id() -> str:
    return str(uuid.uuid4())


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    return _utc(dt).isoformat() if dt is not None else None


@dataclass(frozen=True)
class RetentionPolicy:
    """Plain-English TTL rules for automatic cleanup."""

    soft_deleted_ttl_days: int | None = 30
    conversations_ttl_days: int | None = None
    notes_ttl_days: int | None = None
    tasks_ttl_days: int | None = None
    events_ttl_days: int | None = None

    def describe(self) -> list[str]:
        rules = [
            f"Soft-deleted records are permanently purged after {self.soft_deleted_ttl_days} day(s)."
            if self.soft_deleted_ttl_days is not None
            else "Soft-deleted records are kept until manually purged.",
        ]
        for label, days in (
            ("Conversations", self.conversations_ttl_days),
            ("Notes", self.notes_ttl_days),
            ("Tasks", self.tasks_ttl_days),
            ("Events", self.events_ttl_days),
        ):
            rules.append(
                f"{label}: expire {days} day(s) after creation."
                if days is not None
                else f"{label}: kept forever unless an explicit expires_at is set."
            )
        return rules


@dataclass
class MergeOutcome:
    record: dict[str, Any]
    had_conflict: bool = False
    conflicted_fields: list[str] = field(default_factory=list)


def _three_way_merge(
    *,
    base: dict[str, Any],
    current: dict[str, Any],
    incoming: dict[str, Any],
    current_version: int,
    expected_version: int,
    text_fields: set[str],
    list_fields: set[str],
) -> tuple[dict[str, Any], list[str]]:
    """Combine concurrent edits deterministically without dropping changes."""
    merged = dict(current)
    conflicted: list[str] = []

    for key, inc_val in incoming.items():
        if inc_val is None:
            continue
        curr_val = current.get(key)
        base_val = base.get(key)
        if inc_val == curr_val or inc_val == base_val:
            continue
        if curr_val == base_val:
            merged[key] = inc_val
            continue

        if key in list_fields and isinstance(curr_val, list) and isinstance(inc_val, list):
            merged[key] = list(dict.fromkeys([*curr_val, *inc_val]))
        elif key in text_fields:
            merged[key] = (
                f"<<<<<<< current (v{current_version})\n"
                f"{curr_val}\n"
                f"=======\n"
                f"{inc_val}\n"
                f">>>>>>> incoming (from v{expected_version})"
            )
            conflicted.append(key)
        else:
            merged[key] = inc_val
            conflicted.append(key)

    return merged, conflicted


class AssistantRepository:
    """Single clean data-access boundary over async SQLite + FTS5 + history + TTL."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        retention: RetentionPolicy | None = None,
    ) -> None:
        self._sessions = session_factory
        self.retention = retention or RetentionPolicy()

    # ------------------------------------------------------------------
    # Shared internal helpers
    # ------------------------------------------------------------------
    @staticmethod
    async def _add_history(
        sess: AsyncSession,
        *,
        entity_type: str,
        entity_id: str,
        version: int,
        operation: str,
        snapshot: dict[str, Any],
        changed_by: str = "system",
    ) -> None:
        sess.add(
            RecordHistoryRow(
                id=_new_id(),
                entity_type=entity_type,
                entity_id=entity_id,
                version=version,
                operation=operation,
                snapshot_json=json.dumps(snapshot, ensure_ascii=False, default=str),
                changed_by=changed_by,
                changed_at=utc_now(),
            )
        )

    @staticmethod
    async def _base_snapshot(
        sess: AsyncSession, *, entity_type: str, entity_id: str, version: int
    ) -> dict[str, Any]:
        row = (
            await sess.execute(
                select(RecordHistoryRow)
                .where(
                    RecordHistoryRow.entity_type == entity_type,
                    RecordHistoryRow.entity_id == entity_id,
                    RecordHistoryRow.version == version,
                )
                .order_by(RecordHistoryRow.changed_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        return json.loads(row.snapshot_json) if row is not None else {}

    @staticmethod
    async def _sync_fts(
        sess: AsyncSession, *, entity_type: str, entity_id: str, title: str, body: str
    ) -> None:
        await sess.execute(
            text("DELETE FROM search_fts WHERE entity_type = :t AND entity_id = :i"),
            {"t": entity_type, "i": entity_id},
        )
        await sess.execute(
            text(
                "INSERT INTO search_fts (entity_type, entity_id, title, body) "
                "VALUES (:t, :i, :title, :body)"
            ),
            {"t": entity_type, "i": entity_id, "title": title, "body": body},
        )

    @staticmethod
    async def _delete_fts(sess: AsyncSession, *, entity_type: str, entity_id: str) -> None:
        await sess.execute(
            text("DELETE FROM search_fts WHERE entity_type = :t AND entity_id = :i"),
            {"t": entity_type, "i": entity_id},
        )

    @staticmethod
    async def _unlink_all(sess: AsyncSession, *, entity_type: str, entity_id: str) -> None:
        await sess.execute(
            delete(EntityLinkRow).where(
                ((EntityLinkRow.source_type == entity_type) & (EntityLinkRow.source_id == entity_id))
                | ((EntityLinkRow.target_type == entity_type) & (EntityLinkRow.target_id == entity_id))
            )
        )

    # ------------------------------------------------------------------
    # Serializers
    # ------------------------------------------------------------------
    @staticmethod
    def _note_dict(r: NoteRow) -> dict[str, Any]:
        return {
            "id": r.id,
            "version": r.version,
            "title": r.title,
            "content": r.content,
            "summary": r.summary,
            "tags": json.loads(r.tags_json),
            "rel_path": r.rel_path,
            "created_at": _iso(r.created_at),
            "updated_at": _iso(r.updated_at),
            "deleted_at": _iso(r.deleted_at),
            "expires_at": _iso(r.expires_at),
        }

    @staticmethod
    def _task_dict(r: TaskRow) -> dict[str, Any]:
        return {
            "id": r.id,
            "version": r.version,
            "title": r.title,
            "description": r.description,
            "status": r.status,
            "priority": r.priority,
            "due_at": _iso(r.due_at),
            "created_at": _iso(r.created_at),
            "updated_at": _iso(r.updated_at),
            "deleted_at": _iso(r.deleted_at),
            "expires_at": _iso(r.expires_at),
        }

    @staticmethod
    def _event_dict(r: EventRow) -> dict[str, Any]:
        return {
            "id": r.id,
            "version": r.version,
            "title": r.title,
            "description": r.description,
            "timezone": r.timezone,
            "start_at": _iso(r.start_at),
            "end_at": _iso(r.end_at),
            "recurrence": json.loads(r.recurrence_json) if r.recurrence_json else None,
            "exdates": json.loads(r.exdates_json or "[]"),
            "overrides": json.loads(r.overrides_json or "{}"),
            "created_at": _iso(r.created_at),
            "updated_at": _iso(r.updated_at),
            "deleted_at": _iso(r.deleted_at),
            "expires_at": _iso(r.expires_at),
        }

    # ------------------------------------------------------------------
    # Notes
    # ------------------------------------------------------------------
    @guarded("note:create")
    async def create_note(
        self,
        *,
        note_id: str | None = None,
        title: str,
        content: str = "",
        tags: list[str] | None = None,
        rel_path: str | None = None,
        expires_at: datetime | None = None,
        changed_by: str = "system",
    ) -> dict[str, Any]:
        now = utc_now()
        exp = _utc(expires_at) or (
            now + timedelta(days=self.retention.notes_ttl_days)
            if self.retention.notes_ttl_days is not None
            else None
        )
        tag_list = tags or []
        summary = (content.strip().splitlines()[0] if content.strip() else "")[:120]
        row = NoteRow(
            id=note_id or _new_id(),
            version=1,
            title=title,
            content=content,
            summary=summary,
            tags_json=json.dumps(tag_list, ensure_ascii=False),
            rel_path=rel_path,
            created_at=now,
            updated_at=now,
            expires_at=exp,
        )
        async with self._sessions() as sess:
            sess.add(row)
            snap = self._note_dict(row)
            await self._add_history(
                sess,
                entity_type="note",
                entity_id=row.id,
                version=1,
                operation="create",
                snapshot=snap,
                changed_by=changed_by,
            )
            await self._sync_fts(
                sess,
                entity_type="note",
                entity_id=row.id,
                title=row.title,
                body=f"{row.content}\n{' '.join(tag_list)} {row.title}",
            )
            await sess.commit()
            return snap

    async def get_note(self, note_id: str, *, include_deleted: bool = False) -> dict[str, Any]:
        async with self._sessions() as sess:
            stmt = select(NoteRow).where(NoteRow.id == note_id)
            if not include_deleted:
                stmt = stmt.where(NoteRow.deleted_at.is_(None))
            row = (await sess.execute(stmt)).scalar_one_or_none()
            if row is None:
                raise NotFoundError("note", note_id)
            return self._note_dict(row)

    async def list_notes(
        self, *, include_deleted: bool = False, q: str | None = None,
        sort_by: str = "updated_at", descending: bool = True,
        offset: int = 0, limit: int | None = None,
    ) -> list[dict[str, Any]] | dict[str, Any]:
        async with self._sessions() as sess:
            columns = {"updated_at": NoteRow.updated_at, "created_at": NoteRow.created_at, "title": NoteRow.title}
            filters = []
            if not include_deleted:
                filters.append(NoteRow.deleted_at.is_(None))
            if q and q.strip():
                pattern = f"%{q.strip()}%"
                filters.append(or_(NoteRow.title.ilike(pattern), NoteRow.content.ilike(pattern)))
            stmt = select(NoteRow).where(*filters)
            total = await sess.scalar(select(func.count()).select_from(stmt.subquery()))
            order_column = columns[sort_by]
            stmt = stmt.order_by(order_column.desc() if descending else order_column.asc(), NoteRow.id.asc())
            rows = (await sess.execute(stmt.offset(offset).limit(limit))).scalars().all()
            items = [self._note_dict(r) for r in rows]
            if limit is None and not q and not offset and sort_by == "updated_at" and descending and not include_deleted:
                return items
            return {"items": items, "total": total or 0, "offset": offset, "limit": limit}

    @guarded("note:update")
    async def update_note(
        self,
        note_id: str,
        *,
        expected_version: int,
        title: str | None = None,
        content: str | None = None,
        tags: list[str] | None = None,
        on_conflict: str = "auto_merge",
        changed_by: str = "system",
    ) -> MergeOutcome:
        incoming = {"title": title, "content": content, "tags": tags}
        async with self._sessions() as sess:
            row = (
                await sess.execute(
                    select(NoteRow).where(NoteRow.id == note_id, NoteRow.deleted_at.is_(None))
                )
            ).scalar_one_or_none()
            if row is None:
                raise NotFoundError("note", note_id)

            curr = self._note_dict(row)
            had_conflict = False
            conflicts: list[str] = []
            if expected_version != row.version:
                base = await self._base_snapshot(
                    sess, entity_type="note", entity_id=note_id, version=expected_version
                )
                merged, conflicts = _three_way_merge(
                    base=base,
                    current=curr,
                    incoming=incoming,
                    current_version=row.version,
                    expected_version=expected_version,
                    text_fields={"title", "content"},
                    list_fields={"tags"},
                )
                if conflicts and on_conflict == "raise":
                    raise ConflictError(
                        f"Concurrent edit conflict on note '{note_id}': {', '.join(conflicts)}",
                        details={"fields": conflicts},
                    )
                had_conflict = bool(conflicts)
                op = "merge"
            else:
                merged = {**curr, **{k: v for k, v in incoming.items() if v is not None}}
                op = "update"

            row.title = merged["title"]
            row.content = merged["content"]
            row.summary = (row.content.strip().splitlines()[0] if row.content.strip() else "")[:120]
            row.tags_json = json.dumps(merged["tags"], ensure_ascii=False)
            row.version += 1
            row.updated_at = utc_now()

            snap = self._note_dict(row)
            await self._add_history(
                sess,
                entity_type="note",
                entity_id=row.id,
                version=row.version,
                operation=op,
                snapshot=snap,
                changed_by=changed_by,
            )
            await self._sync_fts(
                sess,
                entity_type="note",
                entity_id=row.id,
                title=row.title,
                body=f"{row.content}\n{' '.join(merged['tags'])}",
            )
            await sess.commit()
            return MergeOutcome(record=snap, had_conflict=had_conflict, conflicted_fields=conflicts)

    @guarded("note:delete")
    async def soft_delete_note(self, note_id: str, *, changed_by: str = "system") -> dict[str, Any]:
        async with self._sessions() as sess:
            row = (await sess.execute(select(NoteRow).where(NoteRow.id == note_id))).scalar_one_or_none()
            if row is None:
                raise NotFoundError("note", note_id)
            row.deleted_at = utc_now()
            row.updated_at = row.deleted_at
            row.version += 1
            snap = self._note_dict(row)
            await self._delete_fts(sess, entity_type="note", entity_id=note_id)
            await self._add_history(
                sess,
                entity_type="note",
                entity_id=note_id,
                version=row.version,
                operation="soft_delete",
                snapshot=snap,
                changed_by=changed_by,
            )
            await self._delete_fts(sess, entity_type="note", entity_id=note_id)
            await sess.commit()
            return snap

    @guarded("note:restore")
    async def restore_note(self, note_id: str, *, changed_by: str = "system") -> dict[str, Any]:
        async with self._sessions() as sess:
            row = (await sess.execute(select(NoteRow).where(NoteRow.id == note_id))).scalar_one_or_none()
            if row is None:
                raise NotFoundError("note", note_id)
            row.deleted_at = None
            row.updated_at = utc_now()
            row.version += 1
            tags = json.loads(row.tags_json)
            snap = self._note_dict(row)
            await self._sync_fts(
                sess,
                entity_type="note",
                entity_id=row.id,
                title=row.title,
                body=f"{row.content}\n{' '.join(tags)} {row.title}",
            )
            await self._add_history(
                sess,
                entity_type="note",
                entity_id=row.id,
                version=row.version,
                operation="restore",
                snapshot=snap,
                changed_by=changed_by,
            )
            await sess.commit()
            return snap

    @guarded("note:restore_version")
    async def restore_note_version(
        self, note_id: str, target_version: int, *, changed_by: str = "system"
    ) -> dict[str, Any]:
        async with self._sessions() as sess:
            row = (await sess.execute(select(NoteRow).where(NoteRow.id == note_id))).scalar_one_or_none()
            if row is None:
                raise NotFoundError("note", note_id)
            snap = await self._base_snapshot(
                sess, entity_type="note", entity_id=note_id, version=target_version
            )
            if not snap:
                raise NotFoundError("note_version", f"{note_id}@v{target_version}")
            row.title = snap["title"]
            row.content = snap["content"]
            row.summary = (row.content.strip().splitlines()[0] if row.content.strip() else "")[:120]
            row.tags_json = json.dumps(snap.get("tags", []), ensure_ascii=False)
            row.deleted_at = None
            row.updated_at = utc_now()
            row.version += 1
            new_snap = self._note_dict(row)
            await self._sync_fts(
                sess,
                entity_type="note",
                entity_id=row.id,
                title=row.title,
                body=f"{row.content}\n{' '.join(snap.get('tags', []))}",
            )
            await self._add_history(
                sess,
                entity_type="note",
                entity_id=row.id,
                version=row.version,
                operation="restore",
                snapshot=new_snap,
                changed_by=changed_by,
            )
            await sess.commit()
            return new_snap

    # ------------------------------------------------------------------
    # Tasks
    # ------------------------------------------------------------------
    @guarded("task:create")
    async def create_task(
        self,
        *,
        task_id: str | None = None,
        title: str,
        description: str = "",
        status: str = "open",
        priority: int = 3,
        due_at: datetime | None = None,
        expires_at: datetime | None = None,
        changed_by: str = "system",
    ) -> dict[str, Any]:
        now = utc_now()
        exp = _utc(expires_at) or (
            now + timedelta(days=self.retention.tasks_ttl_days)
            if self.retention.tasks_ttl_days is not None
            else None
        )
        row = TaskRow(
            id=task_id or _new_id(),
            version=1,
            title=title,
            description=description,
            status=status,
            priority=priority,
            due_at=_utc(due_at),
            created_at=now,
            updated_at=now,
            expires_at=exp,
        )
        async with self._sessions() as sess:
            sess.add(row)
            snap = self._task_dict(row)
            await self._add_history(
                sess,
                entity_type="task",
                entity_id=row.id,
                version=1,
                operation="create",
                snapshot=snap,
                changed_by=changed_by,
            )
            await self._sync_fts(
                sess,
                entity_type="task",
                entity_id=row.id,
                title=row.title,
                body=f"{row.description} {row.title}",
            )
            await sess.commit()
            return snap

    async def get_task(self, task_id: str, *, include_deleted: bool = False) -> dict[str, Any]:
        async with self._sessions() as sess:
            stmt = select(TaskRow).where(TaskRow.id == task_id)
            if not include_deleted:
                stmt = stmt.where(TaskRow.deleted_at.is_(None))
            row = (await sess.execute(stmt)).scalar_one_or_none()
            if row is None:
                raise NotFoundError("task", task_id)
            return self._task_dict(row)

    async def list_tasks(
        self, *, status: str | None = None, include_deleted: bool = False,
        q: str | None = None, sort_by: str = "updated_at", descending: bool = True,
        offset: int = 0, limit: int | None = None,
    ) -> list[dict[str, Any]] | dict[str, Any]:
        async with self._sessions() as sess:
            columns = {"updated_at": TaskRow.updated_at, "created_at": TaskRow.created_at, "title": TaskRow.title, "priority": TaskRow.priority, "due_at": TaskRow.due_at}
            filters = []
            if not include_deleted:
                filters.append(TaskRow.deleted_at.is_(None))
            if status is not None:
                filters.append(TaskRow.status == status)
            if q and q.strip():
                pattern = f"%{q.strip()}%"
                filters.append(or_(TaskRow.title.ilike(pattern), TaskRow.description.ilike(pattern)))
            stmt = select(TaskRow).where(*filters)
            total = await sess.scalar(select(func.count()).select_from(stmt.subquery()))
            order_column = columns[sort_by]
            stmt = stmt.order_by(order_column.desc() if descending else order_column.asc(), TaskRow.id.asc())
            rows = (await sess.execute(stmt.offset(offset).limit(limit))).scalars().all()
            items = [self._task_dict(r) for r in rows]
            if limit is None and not q and not offset and sort_by == "updated_at" and descending and status is None:
                return items
            return {"items": items, "total": total or 0, "offset": offset, "limit": limit}

    @guarded("task:update")
    async def update_task(
        self,
        task_id: str,
        *,
        expected_version: int,
        title: str | None = None,
        description: str | None = None,
        status: str | None = None,
        priority: int | None = None,
        due_at: datetime | None = None,
        on_conflict: str = "auto_merge",
        changed_by: str = "system",
    ) -> MergeOutcome:
        incoming = {
            "title": title,
            "description": description,
            "status": status,
            "priority": priority,
            "due_at": _iso(due_at),
        }
        async with self._sessions() as sess:
            row = (
                await sess.execute(
                    select(TaskRow).where(TaskRow.id == task_id, TaskRow.deleted_at.is_(None))
                )
            ).scalar_one_or_none()
            if row is None:
                raise NotFoundError("task", task_id)

            curr = self._task_dict(row)
            had_conflict = False
            conflicts: list[str] = []
            if expected_version != row.version:
                base = await self._base_snapshot(
                    sess, entity_type="task", entity_id=task_id, version=expected_version
                )
                merged, conflicts = _three_way_merge(
                    base=base,
                    current=curr,
                    incoming=incoming,
                    current_version=row.version,
                    expected_version=expected_version,
                    text_fields={"title", "description"},
                    list_fields=set(),
                )
                if conflicts and on_conflict == "raise":
                    raise ConflictError(
                        f"Concurrent edit conflict on task '{task_id}': {', '.join(conflicts)}",
                        details={"fields": conflicts},
                    )
                had_conflict = bool(conflicts)
                op = "merge"
            else:
                merged = {**curr, **{k: v for k, v in incoming.items() if v is not None}}
                op = "update"

            row.title = merged["title"]
            row.description = merged["description"]
            row.status = merged["status"]
            row.priority = int(merged["priority"])
            row.due_at = (
                datetime.fromisoformat(merged["due_at"]) if merged.get("due_at") else None
            )
            row.version += 1
            row.updated_at = utc_now()

            snap = self._task_dict(row)
            await self._add_history(
                sess,
                entity_type="task",
                entity_id=row.id,
                version=row.version,
                operation=op,
                snapshot=snap,
                changed_by=changed_by,
            )
            await self._sync_fts(
                sess,
                entity_type="task",
                entity_id=row.id,
                title=row.title,
                body=f"{row.description} {row.title}",
            )
            await sess.commit()
            return MergeOutcome(record=snap, had_conflict=had_conflict, conflicted_fields=conflicts)

    @guarded("task:delete")
    async def soft_delete_task(self, task_id: str, *, changed_by: str = "system") -> dict[str, Any]:
        async with self._sessions() as sess:
            row = (await sess.execute(select(TaskRow).where(TaskRow.id == task_id))).scalar_one_or_none()
            if row is None:
                raise NotFoundError("task", task_id)
            row.deleted_at = utc_now()
            row.updated_at = row.deleted_at
            row.version += 1
            snap = self._task_dict(row)
            await self._delete_fts(sess, entity_type="task", entity_id=task_id)
            await self._add_history(
                sess,
                entity_type="task",
                entity_id=task_id,
                version=row.version,
                operation="soft_delete",
                snapshot=snap,
                changed_by=changed_by,
            )
            await sess.commit()
            return snap

    @guarded("task:restore")
    async def restore_task(self, task_id: str, *, changed_by: str = "system") -> dict[str, Any]:
        async with self._sessions() as sess:
            row = (await sess.execute(select(TaskRow).where(TaskRow.id == task_id))).scalar_one_or_none()
            if row is None:
                raise NotFoundError("task", task_id)
            row.deleted_at = None
            row.updated_at = utc_now()
            row.version += 1
            snap = self._task_dict(row)
            await self._sync_fts(
                sess,
                entity_type="task",
                entity_id=row.id,
                title=row.title,
                body=f"{row.description} {row.status} {row.title}",
            )
            await self._add_history(
                sess,
                entity_type="task",
                entity_id=row.id,
                version=row.version,
                operation="restore",
                snapshot=snap,
                changed_by=changed_by,
            )
            await sess.commit()
            return snap

    @guarded("task:erase")
    async def hard_delete_task(self, task_id: str) -> None:
        async with self._sessions() as sess:
            row = (await sess.execute(select(TaskRow).where(TaskRow.id == task_id))).scalar_one_or_none()
            if row is None:
                raise NotFoundError("task", task_id)
            await self._delete_fts(sess, entity_type="task", entity_id=task_id)
            await self._unlink_all(sess, entity_type="task", entity_id=task_id)
            await sess.delete(row)
            await sess.commit()

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------
    @guarded("event:create")
    async def create_event(
        self,
        *,
        event_id: str | None = None,
        title: str,
        description: str = "",
        timezone_name: str = "UTC",
        start_at: datetime,
        end_at: datetime,
        recurrence: dict[str, Any] | None = None,
        exdates: list[str] | None = None,
        overrides: dict[str, dict[str, Any]] | None = None,
        expires_at: datetime | None = None,
        changed_by: str = "system",
    ) -> dict[str, Any]:
        now = utc_now()
        exp = _utc(expires_at) or (
            now + timedelta(days=self.retention.events_ttl_days)
            if self.retention.events_ttl_days is not None
            else None
        )
        row = EventRow(
            id=event_id or _new_id(),
            version=1,
            title=title,
            description=description,
            timezone=timezone_name,
            start_at=_utc(start_at),  # type: ignore[arg-type]
            end_at=_utc(end_at),  # type: ignore[arg-type]
            recurrence_json=json.dumps(recurrence) if recurrence else None,
            exdates_json=json.dumps(exdates or []),
            overrides_json=json.dumps(overrides or {}, default=str),
            created_at=now,
            updated_at=now,
            expires_at=exp,
        )
        async with self._sessions() as sess:
            sess.add(row)
            snap = self._event_dict(row)
            await self._add_history(
                sess,
                entity_type="event",
                entity_id=row.id,
                version=1,
                operation="create",
                snapshot=snap,
                changed_by=changed_by,
            )
            await sess.commit()
            return snap

    async def get_event(self, event_id: str) -> dict[str, Any]:
        async with self._sessions() as sess:
            row = (
                await sess.execute(
                    select(EventRow).where(EventRow.id == event_id, EventRow.deleted_at.is_(None))
                )
            ).scalar_one_or_none()
            if row is None:
                raise NotFoundError("event", event_id)
            return self._event_dict(row)

    async def list_events(self, *, include_deleted: bool = False) -> list[dict[str, Any]]:
        async with self._sessions() as sess:
            stmt = select(EventRow).order_by(EventRow.start_at.asc())
            if not include_deleted:
                stmt = stmt.where(EventRow.deleted_at.is_(None))
            rows = (await sess.execute(stmt)).scalars().all()
            return [self._event_dict(r) for r in rows]

    @guarded("event:update")
    async def update_event(
        self,
        event_id: str,
        *,
        expected_version: int,
        title: str | None = None,
        description: str | None = None,
        timezone_name: str | None = None,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
        exdates: list[str] | None = None,
        overrides: dict[str, dict[str, Any]] | None = None,
        recurrence: dict[str, Any] | None = None,
        on_conflict: str = "auto_merge",
        changed_by: str = "system",
    ) -> MergeOutcome:
        incoming = {
            "title": title,
            "description": description,
            "timezone": timezone_name,
            "start_at": _iso(start_at),
            "end_at": _iso(end_at),
            "exdates": exdates,
            "overrides": overrides,
            "recurrence": recurrence,
        }
        async with self._sessions() as sess:
            row = (
                await sess.execute(
                    select(EventRow).where(EventRow.id == event_id, EventRow.deleted_at.is_(None))
                )
            ).scalar_one_or_none()
            if row is None:
                raise NotFoundError("event", event_id)

            curr = self._event_dict(row)
            had_conflict = False
            conflicts: list[str] = []
            if expected_version != row.version:
                base = await self._base_snapshot(
                    sess, entity_type="event", entity_id=event_id, version=expected_version
                )
                merged, conflicts = _three_way_merge(
                    base=base,
                    current=curr,
                    incoming=incoming,
                    current_version=row.version,
                    expected_version=expected_version,
                    text_fields={"title", "description"},
                    list_fields={"exdates"},
                )
                if conflicts and on_conflict == "raise":
                    raise ConflictError(
                        f"Concurrent edit conflict on event '{event_id}': {', '.join(conflicts)}",
                        details={"fields": conflicts},
                    )
                had_conflict = bool(conflicts)
                op = "merge"
            else:
                merged = {**curr, **{k: v for k, v in incoming.items() if v is not None}}
                op = "update"

            row.title = merged["title"]
            row.description = merged["description"]
            row.timezone = merged["timezone"]
            row.start_at = datetime.fromisoformat(merged["start_at"])
            row.end_at = datetime.fromisoformat(merged["end_at"])
            row.exdates_json = json.dumps(merged.get("exdates", []))
            row.overrides_json = json.dumps(merged.get("overrides", {}), default=str)
            row.recurrence_json = json.dumps(merged["recurrence"], default=str) if merged.get("recurrence") else None
            row.version += 1
            row.updated_at = utc_now()

            snap = self._event_dict(row)
            await self._add_history(
                sess,
                entity_type="event",
                entity_id=row.id,
                version=row.version,
                operation=op,
                snapshot=snap,
                changed_by=changed_by,
            )
            await sess.commit()
            return MergeOutcome(record=snap, had_conflict=had_conflict, conflicted_fields=conflicts)

    @guarded("event:delete")
    async def soft_delete_event(self, event_id: str, *, changed_by: str = "system") -> dict[str, Any]:
        async with self._sessions() as sess:
            row = (await sess.execute(select(EventRow).where(EventRow.id == event_id))).scalar_one_or_none()
            if row is None:
                raise NotFoundError("event", event_id)
            row.deleted_at = utc_now()
            row.updated_at = row.deleted_at
            row.version += 1
            snap = self._event_dict(row)
            await self._add_history(
                sess,
                entity_type="event",
                entity_id=event_id,
                version=row.version,
                operation="soft_delete",
                snapshot=snap,
                changed_by=changed_by,
            )
            await sess.commit()
            return snap

    # ------------------------------------------------------------------
    # Conversations, Messages (CASCADE), Workflows & Memory Facts
    # ------------------------------------------------------------------
    @guarded("conversation:create")
    async def create_conversation(
        self,
        *,
        conversation_id: str | None = None,
        title: str = "Untitled Conversation",
        messages: list[dict[str, str]] | None = None,
        expires_at: datetime | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        exp = _utc(expires_at) or (
            now + timedelta(days=self.retention.conversations_ttl_days)
            if self.retention.conversations_ttl_days is not None
            else None
        )
        cid = conversation_id or _new_id()
        conv = ConversationRow(
            id=cid,
            version=1,
            title=title,
            created_at=now,
            updated_at=now,
            expires_at=exp,
        )
        async with self._sessions() as sess:
            sess.add(conv)
            msg_dicts: list[dict[str, Any]] = []
            for m in messages or []:
                mid = m.get("id") or _new_id()
                mrow = MessageRow(
                    id=mid,
                    version=1,
                    conversation_id=cid,
                    role=m["role"],
                    content=m["content"],
                    created_at=now,
                    updated_at=now,
                    expires_at=exp,
                )
                sess.add(mrow)
                await self._sync_fts(
                    sess, entity_type="message", entity_id=mid, title=title, body=f"{m['content']} {title}"
                )
                msg_dicts.append({"id": mid, "role": m["role"], "content": m["content"]})
            await sess.commit()
            return {"id": cid, "title": title, "messages": msg_dicts, "expires_at": _iso(exp)}

    async def get_conversation(self, conversation_id: str) -> dict[str, Any]:
        async with self._sessions() as sess:
            row = (
                await sess.execute(
                    select(ConversationRow)
                    .options(selectinload(ConversationRow.messages))
                    .where(
                        ConversationRow.id == conversation_id,
                        ConversationRow.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if row is None:
                raise NotFoundError("conversation", conversation_id)
            return {
                "id": row.id,
                "title": row.title,
                "messages": [
                    {"id": m.id, "role": m.role, "content": m.content}
                    for m in row.messages
                    if m.deleted_at is None
                ],
            }

    async def list_conversations(self, *, limit: int = 50) -> list[dict[str, Any]]:
        async with self._sessions() as sess:
            rows = (
                await sess.execute(
                    select(ConversationRow)
                    .where(ConversationRow.deleted_at.is_(None))
                    .order_by(ConversationRow.updated_at.desc())
                    .limit(limit)
                )
            ).scalars().all()
            return [
                {"id": r.id, "title": r.title, "updated_at": _iso(r.updated_at)}
                for r in rows
            ]

    @guarded("message:create")
    async def add_message(
        self, conversation_id: str, *, role: str, content: str
    ) -> dict[str, Any]:
        now = utc_now()
        async with self._sessions() as sess:
            conv = (
                await sess.execute(
                    select(ConversationRow).where(
                        ConversationRow.id == conversation_id,
                        ConversationRow.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if conv is None:
                raise NotFoundError("conversation", conversation_id)
            mid = _new_id()
            mrow = MessageRow(
                id=mid,
                conversation_id=conversation_id,
                role=role,
                content=content,
                created_at=now,
            )
            sess.add(mrow)
            conv.updated_at = now
            await self._sync_fts(
                sess,
                entity_type="message",
                entity_id=mid,
                title=conv.title,
                body=f"{content} {conv.title}",
            )
            await sess.commit()
            return {"id": mid, "conversation_id": conversation_id, "role": role, "content": content}

    @guarded("conversation:delete")
    async def hard_delete_conversation(self, conversation_id: str) -> None:
        async with self._sessions() as sess:
            row = (
                await sess.execute(
                    select(ConversationRow)
                    .options(selectinload(ConversationRow.messages))
                    .where(ConversationRow.id == conversation_id)
                )
            ).scalar_one_or_none()
            if row is None:
                raise NotFoundError("conversation", conversation_id)
            for msg in row.messages:
                await self._delete_fts(sess, entity_type="message", entity_id=msg.id)
            await self._unlink_all(sess, entity_type="conversation", entity_id=conversation_id)
            await sess.delete(row)
            await sess.commit()

    @guarded("workflow:create")
    async def create_workflow(
        self,
        *,
        workflow_id: str | None = None,
        name: str,
        description: str = "",
        definition: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        row = WorkflowRow(
            id=workflow_id or _new_id(),
            version=1,
            name=name,
            description=description,
            definition_json=json.dumps(definition or {}),
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        async with self._sessions() as sess:
            sess.add(row)
            await sess.commit()
            return {"id": row.id, "name": row.name, "definition": definition or {}}

    async def list_workflows(self) -> list[dict[str, Any]]:
        async with self._sessions() as sess:
            rows = (
                await sess.execute(select(WorkflowRow).where(WorkflowRow.deleted_at.is_(None)))
            ).scalars().all()
            return [
                {"id": r.id, "name": r.name, "definition": json.loads(r.definition_json)}
                for r in rows
            ]

    async def create_memory_fact(
        self,
        *,
        fact_id: str | None = None,
        subject: str,
        fact_text: str,
        source: str = "manual",
        confidence: float = 1.0,
    ) -> dict[str, Any]:
        # Keep the repository entry point compatible while enforcing the shared write rules.
        from assistant.services.memory import MemoryControlService
        result = await MemoryControlService(self._sessions).remember(
            fact_id=fact_id, subject=subject, fact_text=fact_text, source=source, confidence=confidence)
        return result["fact"]

    async def list_memory_facts(self, *, subject: str | None = None) -> list[dict[str, Any]]:
        async with self._sessions() as sess:
            stmt = select(MemoryFactRow).where(MemoryFactRow.deleted_at.is_(None))
            if subject:
                stmt = stmt.where(MemoryFactRow.subject == subject)
            rows = (await sess.execute(stmt)).scalars().all()
            return [
                {"id": r.id, "subject": r.subject, "fact_text": r.fact_text, "source": r.source}
                for r in rows
            ]

    # ------------------------------------------------------------------
    # Peer Links, History & Unified FTS5 Search
    # ------------------------------------------------------------------
    async def link_entities(
        self,
        source_type: str,
        source_id: str,
        target_type: str,
        target_id: str,
        *,
        link_kind: str = "related",
    ) -> str:
        link_id = _new_id()
        async with self._sessions() as sess:
            sess.add(
                EntityLinkRow(
                    id=link_id,
                    source_type=source_type,
                    source_id=source_id,
                    target_type=target_type,
                    target_id=target_id,
                    link_kind=link_kind,
                    created_at=utc_now(),
                )
            )
            await sess.commit()
            return link_id

    async def get_links(self, entity_type: str, entity_id: str) -> list[dict[str, str]]:
        async with self._sessions() as sess:
            rows = (
                await sess.execute(
                    select(EntityLinkRow).where(
                        ((EntityLinkRow.source_type == entity_type) & (EntityLinkRow.source_id == entity_id))
                        | ((EntityLinkRow.target_type == entity_type) & (EntityLinkRow.target_id == entity_id))
                    )
                )
            ).scalars().all()
            return [
                {
                    "id": r.id,
                    "source_type": r.source_type,
                    "source_id": r.source_id,
                    "target_type": r.target_type,
                    "target_id": r.target_id,
                    "link_kind": r.link_kind,
                }
                for r in rows
            ]

    async def get_history(self, entity_type: str, entity_id: str) -> list[dict[str, Any]]:
        async with self._sessions() as sess:
            rows = (
                await sess.execute(
                    select(RecordHistoryRow)
                    .where(
                        RecordHistoryRow.entity_type == entity_type,
                        RecordHistoryRow.entity_id == entity_id,
                    )
                    .order_by(RecordHistoryRow.version.asc(), RecordHistoryRow.changed_at.asc())
                )
            ).scalars().all()
            return [
                {
                    "version": r.version,
                    "operation": r.operation,
                    "changed_by": r.changed_by,
                    "changed_at": _iso(r.changed_at),
                    "snapshot": json.loads(r.snapshot_json),
                }
                for r in rows
            ]

    async def search(
        self, query: str, *, entity_types: list[str] | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        cleaned = query.strip()
        if not cleaned:
            return []
        sql = """
            SELECT entity_type, entity_id, title,
                   snippet(search_fts, 3, '[', ']', '...', 12) AS snippet,
                   bm25(search_fts) AS rank
            FROM search_fts
            WHERE search_fts MATCH :q
        """
        params: dict[str, Any] = {"q": cleaned, "limit": limit}
        if entity_types:
            placeholders = ", ".join(f":t{i}" for i in range(len(entity_types)))
            sql += f" AND entity_type IN ({placeholders})"
            for i, et in enumerate(entity_types):
                params[f"t{i}"] = et
        sql += " ORDER BY rank LIMIT :limit"

        async with self._sessions() as sess:
            rows = (await sess.execute(text(sql), params)).fetchall()
            return [
                {
                    "entity_type": r[0],
                    "entity_id": r[1],
                    "title": r[2],
                    "snippet": r[3],
                    "rank": float(r[4]),
                }
                for r in rows
            ]

    # ------------------------------------------------------------------
    # Retention Preview & Safe Purge
    # ------------------------------------------------------------------
    async def preview_expiring(
        self, *, within_days: int = 7, as_of: datetime | None = None
    ) -> list[dict[str, Any]]:
        now = _utc(as_of) or utc_now()
        horizon = now + timedelta(days=within_days)
        results: list[dict[str, Any]] = []

        async with self._sessions() as sess:
            for label, cls in (
                ("note", NoteRow),
                ("task", TaskRow),
                ("event", EventRow),
                ("conversation", ConversationRow),
            ):
                rows = (
                    await sess.execute(
                        select(cls).where(cls.expires_at.is_not(None), cls.expires_at <= horizon)
                    )
                ).scalars().all()
                for row in rows:
                    results.append(
                        {
                            "entity_type": label,
                            "entity_id": row.id,
                            "reason": "expires_at",
                            "expires_at": _iso(row.expires_at),
                        }
                    )

            if self.retention.soft_deleted_ttl_days is not None:
                cutoff = horizon - timedelta(days=self.retention.soft_deleted_ttl_days)
                for label, cls in (
                    ("note", NoteRow),
                    ("task", TaskRow),
                    ("event", EventRow),
                    ("conversation", ConversationRow),
                ):
                    rows = (
                        await sess.execute(
                            select(cls).where(cls.deleted_at.is_not(None), cls.deleted_at <= cutoff)
                        )
                    ).scalars().all()
                    for row in rows:
                        purge_at = _utc(row.deleted_at) + timedelta(
                            days=self.retention.soft_deleted_ttl_days
                        )
                        results.append(
                            {
                                "entity_type": label,
                                "entity_id": row.id,
                                "reason": "soft_deleted_grace_period",
                                "expires_at": purge_at.isoformat(),
                            }
                        )
        return results

    async def purge_expired(self, *, as_of: datetime | None = None) -> dict[str, int]:
        now = _utc(as_of) or utc_now()
        purged: dict[str, int] = {}
        soft_cutoff = (
            now - timedelta(days=self.retention.soft_deleted_ttl_days)
            if self.retention.soft_deleted_ttl_days is not None
            else None
        )

        async with self._sessions() as sess:
            for label, cls, has_fts in (
                ("note", NoteRow, True),
                ("task", TaskRow, True),
                ("event", EventRow, False),
                ("conversation", ConversationRow, False),
            ):
                cond = cls.expires_at.is_not(None) & (cls.expires_at <= now)
                if soft_cutoff is not None:
                    cond = cond | (cls.deleted_at.is_not(None) & (cls.deleted_at <= soft_cutoff))
                rows = (await sess.execute(select(cls).where(cond))).scalars().all()
                for row in rows:
                    if has_fts:
                        await self._delete_fts(sess, entity_type=label, entity_id=row.id)
                    if label == "conversation":
                        msg_ids = (
                            await sess.execute(
                                select(MessageRow.id).where(MessageRow.conversation_id == row.id)
                            )
                        ).scalars().all()
                        for mid in msg_ids:
                            await self._delete_fts(sess, entity_type="message", entity_id=mid)
                    await self._unlink_all(sess, entity_type=label, entity_id=row.id)
                    await sess.delete(row)
                purged[label] = len(rows)
            await sess.commit()
        return purged

    # ------------------------------------------------------------------
    # Idempotency & Hook Delivery Logs (M3)
    # ------------------------------------------------------------------
    async def get_idempotency(self, key: str) -> dict[str, Any] | None:
        async with self._sessions() as sess:
            row = (
                await sess.execute(
                    select(IdempotencyRecordRow).where(IdempotencyRecordRow.key == key)
                )
            ).scalar_one_or_none()
            if row is None:
                return None
            return {
                "key": row.key,
                "request_hash": row.request_hash,
                "status_code": row.status_code,
                "response": json.loads(row.response_json),
            }

    async def save_idempotency(
        self,
        *,
        key: str,
        method: str,
        path: str,
        request_hash: str,
        status_code: int,
        response: Any,
    ) -> None:
        async with self._sessions() as sess:
            existing = (
                await sess.execute(
                    select(IdempotencyRecordRow).where(IdempotencyRecordRow.key == key)
                )
            ).scalar_one_or_none()
            if existing is None:
                sess.add(
                    IdempotencyRecordRow(
                        key=key,
                        method=method,
                        path=path,
                        request_hash=request_hash,
                        status_code=status_code,
                        response_json=json.dumps(response, ensure_ascii=False, default=str),
                        created_at=utc_now(),
                    )
                )
                await sess.commit()

    async def record_hook_delivery(
        self, *, hook_name: str, event_type: str, payload: dict[str, Any], status: str, detail: str = ""
    ) -> str:
        delivery_id = _new_id()
        async with self._sessions() as sess:
            sess.add(
                HookDeliveryRow(
                    id=delivery_id,
                    hook_name=hook_name,
                    event_type=event_type,
                    payload_json=json.dumps(payload, ensure_ascii=False, default=str),
                    status=status,
                    detail=detail,
                    delivered_at=utc_now(),
                )
            )
            await sess.commit()
            return delivery_id

    async def list_hook_deliveries(self, *, limit: int = 50) -> list[dict[str, Any]]:
        async with self._sessions() as sess:
            rows = (
                await sess.execute(
                    select(HookDeliveryRow)
                    .order_by(HookDeliveryRow.delivered_at.desc())
                    .limit(limit)
                )
            ).scalars().all()
            return [
                {
                    "id": r.id,
                    "hook_name": r.hook_name,
                    "event_type": r.event_type,
                    "payload": json.loads(r.payload_json),
                    "status": r.status,
                    "detail": r.detail,
                    "delivered_at": _iso(r.delivered_at),
                }
                for r in rows
            ]
