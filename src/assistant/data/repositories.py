"""Repository / data-access layer for Milestone 2 (SQLite + FTS5 + History + Merge + TTL)."""

from __future__ import annotations

import json
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from assistant.core.errors import MergeConflictError, RecordNotFoundError
from assistant.core.models import (
    CalendarEvent,
    Conversation,
    MemoryFact,
    Message,
    Note,
    RecurrenceRule,
    Task,
    TaskStatus,
    WorkflowDefinition,
    ensure_tz_aware,
    new_id,
    utc_now,
)
from assistant.core.observability import ObservabilitySystem
from assistant.data.database import DatabaseManager
from assistant.data.migrations import upgrade_to
from assistant.data.orm import (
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
)


@dataclass(frozen=True)
class RetentionPolicy:
    """Plain-English TTL rules for automatic data cleanup."""

    soft_deleted_ttl_days: int | None = 30
    conversations_ttl_days: int | None = None
    notes_ttl_days: int | None = None
    tasks_ttl_days: int | None = None
    events_ttl_days: int | None = None
    workflows_ttl_days: int | None = None
    memory_ttl_days: int | None = None

    def describe(self) -> list[str]:
        """Return human-readable explanations of active retention rules."""
        rules = [
            f"Soft-deleted records are permanently purged after {self.soft_deleted_ttl_days} day(s)."
            if self.soft_deleted_ttl_days is not None
            else "Soft-deleted records are kept indefinitely until manually purged.",
        ]
        for label, days in (
            ("Conversations", self.conversations_ttl_days),
            ("Notes", self.notes_ttl_days),
            ("Tasks", self.tasks_ttl_days),
            ("Events", self.events_ttl_days),
            ("Workflows", self.workflows_ttl_days),
            ("Memory facts", self.memory_ttl_days),
        ):
            if days is None:
                rules.append(f"{label}: kept forever unless an explicit expires_at is set.")
            else:
                rules.append(f"{label}: expire {days} day(s) after creation unless extended.")
        return rules


@dataclass(frozen=True)
class SearchHit:
    """Ranked FTS5 search hit across notes, tasks, and messages."""

    entity_type: str
    entity_id: str
    title: str
    snippet: str
    rank: float


@dataclass
class MergeResult:
    """Outcome of an update or concurrent 3-way git-style merge."""

    record: Any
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
    """Deterministic 3-way merge preserving both edits on text conflicts."""
    merged = dict(current)
    conflicted: list[str] = []

    for key, inc_val in incoming.items():
        curr_val = current.get(key)
        base_val = base.get(key)

        if inc_val == curr_val or inc_val == base_val:
            continue
        if curr_val == base_val:
            merged[key] = inc_val
            continue

        # Both writers modified `key` differently since `expected_version`.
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


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


class AssistantStore:
    """Facade exposing clean repositories, FTS5 search, history, links, and TTL."""

    def __init__(
        self,
        db: DatabaseManager,
        *,
        observability: ObservabilitySystem | None = None,
        retention: RetentionPolicy | None = None,
        auto_migrate: bool = True,
    ) -> None:
        self.db = db
        self.obs = observability
        self.retention = retention or RetentionPolicy()
        if auto_migrate:
            upgrade_to(self.db)

    def _observe(self, action: str) -> Any:
        if self.obs is None:
            return nullcontext()
        return self.obs.start_run("data", action)

    @staticmethod
    def _record_history(
        sess: Session,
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
                id=new_id(),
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
    def _sync_fts(
        sess: Session, *, entity_type: str, entity_id: str, title: str, body: str
    ) -> None:
        sess.execute(
            text("DELETE FROM search_fts WHERE entity_type = :t AND entity_id = :i"),
            {"t": entity_type, "i": entity_id},
        )
        sess.execute(
            text(
                "INSERT INTO search_fts (entity_type, entity_id, title, body) "
                "VALUES (:t, :i, :title, :body)"
            ),
            {"t": entity_type, "i": entity_id, "title": title, "body": body},
        )

    @staticmethod
    def _delete_fts(sess: Session, *, entity_type: str, entity_id: str) -> None:
        sess.execute(
            text("DELETE FROM search_fts WHERE entity_type = :t AND entity_id = :i"),
            {"t": entity_type, "i": entity_id},
        )

    @staticmethod
    def _unlink_all(sess: Session, *, entity_type: str, entity_id: str) -> None:
        sess.execute(
            delete(EntityLinkRow).where(
                ((EntityLinkRow.source_type == entity_type) & (EntityLinkRow.source_id == entity_id))
                | ((EntityLinkRow.target_type == entity_type) & (EntityLinkRow.target_id == entity_id))
            )
        )

    @staticmethod
    def _base_snapshot(
        sess: Session, *, entity_type: str, entity_id: str, version: int
    ) -> dict[str, Any]:
        row = sess.execute(
            select(RecordHistoryRow)
            .where(
                RecordHistoryRow.entity_type == entity_type,
                RecordHistoryRow.entity_id == entity_id,
                RecordHistoryRow.version == version,
            )
            .order_by(RecordHistoryRow.changed_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        return json.loads(row.snapshot_json) if row is not None else {}

    @staticmethod
    def _default_expiry(now: datetime, ttl_days: int | None, explicit: datetime | None) -> datetime | None:
        if explicit is not None:
            return ensure_tz_aware(explicit, "UTC")
        if ttl_days is None:
            return None
        return now + timedelta(days=ttl_days)

    # ------------------------------------------------------------------
    # Notes
    # ------------------------------------------------------------------
    @staticmethod
    def _note_to_model(row: NoteRow) -> Note:
        return Note(
            id=row.id,
            schema_version=row.schema_version,
            version=row.version,
            title=row.title,
            content=row.content,
            tags=json.loads(row.tags_json),
            rel_path=row.rel_path,
            created_at=row.created_at,
            updated_at=row.updated_at,
            deleted_at=row.deleted_at,
            expires_at=row.expires_at,
        )

    @staticmethod
    def _note_snapshot(row: NoteRow) -> dict[str, Any]:
        return {
            "id": row.id,
            "schema_version": row.schema_version,
            "version": row.version,
            "title": row.title,
            "content": row.content,
            "tags": json.loads(row.tags_json),
            "rel_path": row.rel_path,
            "project_ref": row.project_ref,
            "deleted_at": _iso(row.deleted_at),
            "expires_at": _iso(row.expires_at),
        }

    def create_note(
        self,
        note: Note,
        *,
        project_ref: str | None = None,
        changed_by: str = "system",
    ) -> Note:
        now = utc_now()
        exp = self._default_expiry(now, self.retention.notes_ttl_days, note.expires_at)
        summary = (note.content.strip().splitlines()[0] if note.content.strip() else "")[:120]
        with self.db.session() as sess:
            row = NoteRow(
                id=note.id,
                schema_version=note.schema_version,
                version=1,
                title=note.title,
                content=note.content,
                summary=summary,
                tags_json=json.dumps(note.tags, ensure_ascii=False),
                rel_path=note.rel_path,
                project_ref=project_ref,
                created_at=note.created_at,
                updated_at=now,
                deleted_at=note.deleted_at,
                expires_at=exp,
            )
            sess.add(row)
            self._record_history(
                sess,
                entity_type="note",
                entity_id=row.id,
                version=row.version,
                operation="create",
                snapshot=self._note_snapshot(row),
                changed_by=changed_by,
            )
            if row.deleted_at is None:
                self._sync_fts(
                    sess,
                    entity_type="note",
                    entity_id=row.id,
                    title=row.title,
                    body=f"{row.content}\n{' '.join(note.tags)}",
                )
            return self._note_to_model(row)

    def get_note(self, note_id: str, *, include_deleted: bool = False) -> Note:
        with self.db.session() as sess:
            stmt = select(NoteRow).where(NoteRow.id == note_id)
            if not include_deleted:
                stmt = stmt.where(NoteRow.deleted_at.is_(None))
            row = sess.execute(stmt).scalar_one_or_none()
            if row is None:
                raise RecordNotFoundError("note", note_id)
            return self._note_to_model(row)

    def list_notes(self, *, include_deleted: bool = False) -> list[Note]:
        with self.db.session() as sess:
            stmt = select(NoteRow).order_by(NoteRow.updated_at.desc())
            if not include_deleted:
                stmt = stmt.where(NoteRow.deleted_at.is_(None))
            return [self._note_to_model(r) for r in sess.execute(stmt).scalars()]

    def update_note(
        self,
        note_id: str,
        *,
        expected_version: int,
        title: str | None = None,
        content: str | None = None,
        tags: list[str] | None = None,
        rel_path: str | None = None,
        expires_at: datetime | None = None,
        changed_by: str = "system",
        on_conflict: str = "auto_merge",
    ) -> MergeResult:
        incoming: dict[str, Any] = {}
        if title is not None:
            incoming["title"] = title
        if content is not None:
            incoming["content"] = content
        if tags is not None:
            incoming["tags"] = tags
        if rel_path is not None:
            incoming["rel_path"] = rel_path
        if expires_at is not None:
            incoming["expires_at"] = _iso(ensure_tz_aware(expires_at, "UTC"))

        with self.db.session() as sess:
            row = sess.execute(
                select(NoteRow).where(NoteRow.id == note_id, NoteRow.deleted_at.is_(None))
            ).scalar_one_or_none()
            if row is None:
                raise RecordNotFoundError("note", note_id)

            curr_snap = self._note_snapshot(row)
            had_conflict = False
            conflicted_fields: list[str] = []

            if expected_version != row.version:
                base_snap = self._base_snapshot(
                    sess, entity_type="note", entity_id=note_id, version=expected_version
                )
                merged, conflicted_fields = _three_way_merge(
                    base=base_snap,
                    current=curr_snap,
                    incoming=incoming,
                    current_version=row.version,
                    expected_version=expected_version,
                    text_fields={"title", "content"},
                    list_fields={"tags"},
                )
                if conflicted_fields and on_conflict == "raise":
                    raise MergeConflictError("note", note_id, conflicted_fields)
                had_conflict = bool(conflicted_fields)
                op = "merge"
            else:
                merged = {**curr_snap, **incoming}
                op = "update"

            row.title = merged["title"]
            row.content = merged["content"]
            row.summary = (row.content.strip().splitlines()[0] if row.content.strip() else "")[:120]
            row.tags_json = json.dumps(merged["tags"], ensure_ascii=False)
            row.rel_path = merged.get("rel_path")
            if merged.get("expires_at"):
                row.expires_at = datetime.fromisoformat(merged["expires_at"])
            row.version += 1
            row.updated_at = utc_now()

            self._record_history(
                sess,
                entity_type="note",
                entity_id=row.id,
                version=row.version,
                operation=op,
                snapshot=self._note_snapshot(row),
                changed_by=changed_by,
            )
            self._sync_fts(
                sess,
                entity_type="note",
                entity_id=row.id,
                title=row.title,
                body=f"{row.content}\n{' '.join(merged['tags'])}",
            )
            return MergeResult(
                record=self._note_to_model(row),
                had_conflict=had_conflict,
                conflicted_fields=conflicted_fields,
            )

    def soft_delete_note(self, note_id: str, *, changed_by: str = "system") -> Note:
        with self.db.session() as sess:
            row = sess.execute(select(NoteRow).where(NoteRow.id == note_id)).scalar_one_or_none()
            if row is None:
                raise RecordNotFoundError("note", note_id)
            now = utc_now()
            row.deleted_at = now
            row.updated_at = now
            row.version += 1
            self._delete_fts(sess, entity_type="note", entity_id=note_id)
            self._record_history(
                sess,
                entity_type="note",
                entity_id=row.id,
                version=row.version,
                operation="soft_delete",
                snapshot=self._note_snapshot(row),
                changed_by=changed_by,
            )
            return self._note_to_model(row)

    def restore_note(self, note_id: str, *, changed_by: str = "system") -> Note:
        with self.db.session() as sess:
            row = sess.execute(select(NoteRow).where(NoteRow.id == note_id)).scalar_one_or_none()
            if row is None:
                raise RecordNotFoundError("note", note_id)
            row.deleted_at = None
            row.updated_at = utc_now()
            row.version += 1
            tags = json.loads(row.tags_json)
            self._sync_fts(
                sess,
                entity_type="note",
                entity_id=row.id,
                title=row.title,
                body=f"{row.content}\n{' '.join(tags)}",
            )
            self._record_history(
                sess,
                entity_type="note",
                entity_id=row.id,
                version=row.version,
                operation="restore",
                snapshot=self._note_snapshot(row),
                changed_by=changed_by,
            )
            return self._note_to_model(row)

    def restore_note_version(
        self, note_id: str, target_version: int, *, changed_by: str = "system"
    ) -> Note:
        with self.db.session() as sess:
            row = sess.execute(select(NoteRow).where(NoteRow.id == note_id)).scalar_one_or_none()
            if row is None:
                raise RecordNotFoundError("note", note_id)
            snap = self._base_snapshot(
                sess, entity_type="note", entity_id=note_id, version=target_version
            )
            if not snap:
                raise RecordNotFoundError("note_version", f"{note_id}@v{target_version}")
            row.title = snap["title"]
            row.content = snap["content"]
            row.summary = (row.content.strip().splitlines()[0] if row.content.strip() else "")[:120]
            row.tags_json = json.dumps(snap.get("tags", []), ensure_ascii=False)
            row.rel_path = snap.get("rel_path")
            row.deleted_at = None
            row.updated_at = utc_now()
            row.version += 1
            self._sync_fts(
                sess,
                entity_type="note",
                entity_id=row.id,
                title=row.title,
                body=f"{row.content}\n{' '.join(snap.get('tags', []))}",
            )
            self._record_history(
                sess,
                entity_type="note",
                entity_id=row.id,
                version=row.version,
                operation="restore",
                snapshot=self._note_snapshot(row),
                changed_by=changed_by,
            )
            return self._note_to_model(row)

    def hard_delete_note(self, note_id: str) -> None:
        with self.db.session() as sess:
            row = sess.execute(select(NoteRow).where(NoteRow.id == note_id)).scalar_one_or_none()
            if row is None:
                raise RecordNotFoundError("note", note_id)
            self._delete_fts(sess, entity_type="note", entity_id=note_id)
            self._unlink_all(sess, entity_type="note", entity_id=note_id)
            sess.delete(row)

    # ------------------------------------------------------------------
    # Tasks
    # ------------------------------------------------------------------
    @staticmethod
    def _task_to_model(row: TaskRow) -> Task:
        return Task(
            id=row.id,
            schema_version=row.schema_version,
            version=row.version,
            title=row.title,
            description=row.description,
            status=TaskStatus(row.status),
            priority=row.priority,
            due_at=row.due_at,
            created_at=row.created_at,
            updated_at=row.updated_at,
            deleted_at=row.deleted_at,
            expires_at=row.expires_at,
        )

    @staticmethod
    def _task_snapshot(row: TaskRow) -> dict[str, Any]:
        return {
            "id": row.id,
            "version": row.version,
            "title": row.title,
            "description": row.description,
            "status": row.status,
            "priority": row.priority,
            "due_at": _iso(row.due_at),
            "deleted_at": _iso(row.deleted_at),
            "expires_at": _iso(row.expires_at),
        }

    def create_task(
        self, task: Task, *, project_ref: str | None = None, changed_by: str = "system"
    ) -> Task:
        now = utc_now()
        exp = self._default_expiry(now, self.retention.tasks_ttl_days, task.expires_at)
        with self.db.session() as sess:
            row = TaskRow(
                id=task.id,
                schema_version=task.schema_version,
                version=1,
                title=task.title,
                description=task.description,
                status=task.status.value,
                priority=task.priority,
                due_at=task.due_at,
                project_ref=project_ref,
                created_at=task.created_at,
                updated_at=now,
                deleted_at=task.deleted_at,
                expires_at=exp,
            )
            sess.add(row)
            self._record_history(
                sess,
                entity_type="task",
                entity_id=row.id,
                version=row.version,
                operation="create",
                snapshot=self._task_snapshot(row),
                changed_by=changed_by,
            )
            if row.deleted_at is None:
                self._sync_fts(
                    sess,
                    entity_type="task",
                    entity_id=row.id,
                    title=row.title,
                    body=row.description,
                )
            return self._task_to_model(row)

    def get_task(self, task_id: str, *, include_deleted: bool = False) -> Task:
        with self.db.session() as sess:
            stmt = select(TaskRow).where(TaskRow.id == task_id)
            if not include_deleted:
                stmt = stmt.where(TaskRow.deleted_at.is_(None))
            row = sess.execute(stmt).scalar_one_or_none()
            if row is None:
                raise RecordNotFoundError("task", task_id)
            return self._task_to_model(row)

    def list_tasks(
        self, *, status: TaskStatus | None = None, include_deleted: bool = False
    ) -> list[Task]:
        with self.db.session() as sess:
            stmt = select(TaskRow).order_by(TaskRow.priority.asc(), TaskRow.updated_at.desc())
            if not include_deleted:
                stmt = stmt.where(TaskRow.deleted_at.is_(None))
            if status is not None:
                stmt = stmt.where(TaskRow.status == status.value)
            return [self._task_to_model(r) for r in sess.execute(stmt).scalars()]

    def update_task(
        self,
        task_id: str,
        *,
        expected_version: int,
        title: str | None = None,
        description: str | None = None,
        status: TaskStatus | None = None,
        priority: int | None = None,
        due_at: datetime | None = None,
        changed_by: str = "system",
        on_conflict: str = "auto_merge",
    ) -> MergeResult:
        incoming: dict[str, Any] = {}
        if title is not None:
            incoming["title"] = title
        if description is not None:
            incoming["description"] = description
        if status is not None:
            incoming["status"] = status.value
        if priority is not None:
            incoming["priority"] = priority
        if due_at is not None:
            incoming["due_at"] = _iso(ensure_tz_aware(due_at, "UTC"))

        with self.db.session() as sess:
            row = sess.execute(
                select(TaskRow).where(TaskRow.id == task_id, TaskRow.deleted_at.is_(None))
            ).scalar_one_or_none()
            if row is None:
                raise RecordNotFoundError("task", task_id)

            curr_snap = self._task_snapshot(row)
            had_conflict = False
            conflicted_fields: list[str] = []

            if expected_version != row.version:
                base_snap = self._base_snapshot(
                    sess, entity_type="task", entity_id=task_id, version=expected_version
                )
                merged, conflicted_fields = _three_way_merge(
                    base=base_snap,
                    current=curr_snap,
                    incoming=incoming,
                    current_version=row.version,
                    expected_version=expected_version,
                    text_fields={"title", "description"},
                    list_fields=set(),
                )
                if conflicted_fields and on_conflict == "raise":
                    raise MergeConflictError("task", task_id, conflicted_fields)
                had_conflict = bool(conflicted_fields)
                op = "merge"
            else:
                merged = {**curr_snap, **incoming}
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

            self._record_history(
                sess,
                entity_type="task",
                entity_id=row.id,
                version=row.version,
                operation=op,
                snapshot=self._task_snapshot(row),
                changed_by=changed_by,
            )
            self._sync_fts(
                sess,
                entity_type="task",
                entity_id=row.id,
                title=row.title,
                body=row.description,
            )
            return MergeResult(
                record=self._task_to_model(row),
                had_conflict=had_conflict,
                conflicted_fields=conflicted_fields,
            )

    def soft_delete_task(self, task_id: str, *, changed_by: str = "system") -> Task:
        with self.db.session() as sess:
            row = sess.execute(select(TaskRow).where(TaskRow.id == task_id)).scalar_one_or_none()
            if row is None:
                raise RecordNotFoundError("task", task_id)
            now = utc_now()
            row.deleted_at = now
            row.updated_at = now
            row.version += 1
            self._delete_fts(sess, entity_type="task", entity_id=task_id)
            self._record_history(
                sess,
                entity_type="task",
                entity_id=row.id,
                version=row.version,
                operation="soft_delete",
                snapshot=self._task_snapshot(row),
                changed_by=changed_by,
            )
            return self._task_to_model(row)

    def hard_delete_task(self, task_id: str) -> None:
        with self.db.session() as sess:
            row = sess.execute(select(TaskRow).where(TaskRow.id == task_id)).scalar_one_or_none()
            if row is None:
                raise RecordNotFoundError("task", task_id)
            self._delete_fts(sess, entity_type="task", entity_id=task_id)
            self._unlink_all(sess, entity_type="task", entity_id=task_id)
            sess.delete(row)

    # ------------------------------------------------------------------
    # Calendar Events
    # ------------------------------------------------------------------
    @staticmethod
    def _event_to_model(row: EventRow) -> CalendarEvent:
        rec_raw = json.loads(row.recurrence_json) if row.recurrence_json else None
        return CalendarEvent(
            id=row.id,
            schema_version=row.schema_version,
            version=row.version,
            title=row.title,
            description=row.description,
            timezone=row.timezone,
            start_at=ensure_tz_aware(row.start_at, "UTC"),
            end_at=ensure_tz_aware(row.end_at, "UTC"),
            recurrence=RecurrenceRule.model_validate(rec_raw) if rec_raw else None,
            exdates=json.loads(row.exdates_json or "[]"),
            overrides=json.loads(row.overrides_json or "{}"),
            created_at=row.created_at,
            updated_at=row.updated_at,
            deleted_at=row.deleted_at,
            expires_at=row.expires_at,
        )

    @staticmethod
    def _event_snapshot(row: EventRow) -> dict[str, Any]:
        return {
            "id": row.id,
            "version": row.version,
            "title": row.title,
            "description": row.description,
            "timezone": row.timezone,
            "start_at": ensure_tz_aware(row.start_at, "UTC").isoformat(),
            "end_at": ensure_tz_aware(row.end_at, "UTC").isoformat(),
            "recurrence": json.loads(row.recurrence_json) if row.recurrence_json else None,
            "exdates": json.loads(row.exdates_json or "[]"),
            "overrides": json.loads(row.overrides_json or "{}"),
        }

    def create_event(
        self, event: CalendarEvent, *, project_ref: str | None = None, changed_by: str = "system"
    ) -> CalendarEvent:
        now = utc_now()
        exp = self._default_expiry(now, self.retention.events_ttl_days, event.expires_at)
        with self.db.session() as sess:
            row = EventRow(
                id=event.id,
                schema_version=event.schema_version,
                version=1,
                title=event.title,
                description=event.description,
                timezone=event.timezone,
                start_at=event.start_at.astimezone(UTC),
                end_at=event.end_at.astimezone(UTC),
                recurrence_json=(
                    json.dumps(event.recurrence.model_dump(mode="json"), ensure_ascii=False)
                    if event.recurrence
                    else None
                ),
                exdates_json=json.dumps(event.exdates, ensure_ascii=False),
                overrides_json=json.dumps(event.overrides, ensure_ascii=False, default=str),
                project_ref=project_ref,
                created_at=event.created_at,
                updated_at=now,
                deleted_at=event.deleted_at,
                expires_at=exp,
            )
            sess.add(row)
            self._record_history(
                sess,
                entity_type="event",
                entity_id=row.id,
                version=1,
                operation="create",
                snapshot=self._event_snapshot(row),
                changed_by=changed_by,
            )
            return self._event_to_model(row)

    def get_event(self, event_id: str, *, include_deleted: bool = False) -> CalendarEvent:
        with self.db.session() as sess:
            stmt = select(EventRow).where(EventRow.id == event_id)
            if not include_deleted:
                stmt = stmt.where(EventRow.deleted_at.is_(None))
            row = sess.execute(stmt).scalar_one_or_none()
            if row is None:
                raise RecordNotFoundError("event", event_id)
            return self._event_to_model(row)

    def list_events(self, *, include_deleted: bool = False) -> list[CalendarEvent]:
        with self.db.session() as sess:
            stmt = select(EventRow).order_by(EventRow.start_at.asc())
            if not include_deleted:
                stmt = stmt.where(EventRow.deleted_at.is_(None))
            return [self._event_to_model(r) for r in sess.execute(stmt).scalars()]

    def update_event(
        self,
        event_id: str,
        *,
        expected_version: int,
        title: str | None = None,
        description: str | None = None,
        timezone: str | None = None,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
        exdates: list[str] | None = None,
        overrides: dict[str, dict[str, Any]] | None = None,
        changed_by: str = "system",
        on_conflict: str = "auto_merge",
    ) -> MergeResult:
        incoming: dict[str, Any] = {}
        if title is not None:
            incoming["title"] = title
        if description is not None:
            incoming["description"] = description
        if timezone is not None:
            incoming["timezone"] = timezone
        if start_at is not None:
            incoming["start_at"] = ensure_tz_aware(start_at, timezone or "UTC").astimezone(UTC).isoformat()
        if end_at is not None:
            incoming["end_at"] = ensure_tz_aware(end_at, timezone or "UTC").astimezone(UTC).isoformat()
        if exdates is not None:
            incoming["exdates"] = exdates
        if overrides is not None:
            incoming["overrides"] = overrides

        with self.db.session() as sess:
            row = sess.execute(
                select(EventRow).where(EventRow.id == event_id, EventRow.deleted_at.is_(None))
            ).scalar_one_or_none()
            if row is None:
                raise RecordNotFoundError("event", event_id)

            curr_snap = self._event_snapshot(row)
            had_conflict = False
            conflicted_fields: list[str] = []

            if expected_version != row.version:
                base_snap = self._base_snapshot(
                    sess, entity_type="event", entity_id=event_id, version=expected_version
                )
                merged, conflicted_fields = _three_way_merge(
                    base=base_snap,
                    current=curr_snap,
                    incoming=incoming,
                    current_version=row.version,
                    expected_version=expected_version,
                    text_fields={"title", "description"},
                    list_fields={"exdates"},
                )
                if conflicted_fields and on_conflict == "raise":
                    raise MergeConflictError("event", event_id, conflicted_fields)
                had_conflict = bool(conflicted_fields)
                op = "merge"
            else:
                merged = {**curr_snap, **incoming}
                op = "update"

            row.title = merged["title"]
            row.description = merged["description"]
            row.timezone = merged["timezone"]
            row.start_at = datetime.fromisoformat(merged["start_at"])
            row.end_at = datetime.fromisoformat(merged["end_at"])
            row.exdates_json = json.dumps(merged.get("exdates", []), ensure_ascii=False)
            row.overrides_json = json.dumps(merged.get("overrides", {}), ensure_ascii=False, default=str)
            row.version += 1
            row.updated_at = utc_now()

            self._record_history(
                sess,
                entity_type="event",
                entity_id=row.id,
                version=row.version,
                operation=op,
                snapshot=self._event_snapshot(row),
                changed_by=changed_by,
            )
            return MergeResult(
                record=self._event_to_model(row),
                had_conflict=had_conflict,
                conflicted_fields=conflicted_fields,
            )

    def soft_delete_event(self, event_id: str, *, changed_by: str = "system") -> CalendarEvent:
        with self.db.session() as sess:
            row = sess.execute(select(EventRow).where(EventRow.id == event_id)).scalar_one_or_none()
            if row is None:
                raise RecordNotFoundError("event", event_id)
            now = utc_now()
            row.deleted_at = now
            row.updated_at = now
            row.version += 1
            self._record_history(
                sess,
                entity_type="event",
                entity_id=row.id,
                version=row.version,
                operation="soft_delete",
                snapshot=self._event_snapshot(row),
                changed_by=changed_by,
            )
            return self._event_to_model(row)

    # ------------------------------------------------------------------
    # Conversations & Messages (CASCADE ownership)
    # ------------------------------------------------------------------
    def create_conversation(
        self, conv: Conversation, *, changed_by: str = "system"
    ) -> Conversation:
        now = utc_now()
        exp = self._default_expiry(now, self.retention.conversations_ttl_days, conv.expires_at)
        with self.db.session() as sess:
            row = ConversationRow(
                id=conv.id,
                schema_version=conv.schema_version,
                version=1,
                title=conv.title,
                created_at=conv.created_at,
                updated_at=now,
                deleted_at=conv.deleted_at,
                expires_at=exp,
            )
            sess.add(row)
            for msg in conv.messages:
                msg_row = MessageRow(
                    id=msg.id,
                    schema_version=msg.schema_version,
                    version=1,
                    conversation_id=row.id,
                    role=msg.role,
                    content=msg.content,
                    created_at=msg.created_at,
                    updated_at=now,
                    deleted_at=msg.deleted_at,
                    expires_at=exp,
                )
                sess.add(msg_row)
                if msg_row.deleted_at is None:
                    self._sync_fts(
                        sess,
                        entity_type="message",
                        entity_id=msg_row.id,
                        title=row.title,
                        body=msg_row.content,
                    )
            self._record_history(
                sess,
                entity_type="conversation",
                entity_id=row.id,
                version=1,
                operation="create",
                snapshot={"id": row.id, "title": row.title, "message_count": len(conv.messages)},
                changed_by=changed_by,
            )
            sess.flush()
            return self._conversation_to_model(sess, row)

    def add_message(self, conversation_id: str, message: Message) -> Message:
        now = utc_now()
        with self.db.session() as sess:
            conv = sess.execute(
                select(ConversationRow).where(
                    ConversationRow.id == conversation_id,
                    ConversationRow.deleted_at.is_(None),
                )
            ).scalar_one_or_none()
            if conv is None:
                raise RecordNotFoundError("conversation", conversation_id)

            msg_row = MessageRow(
                id=message.id,
                schema_version=message.schema_version,
                version=1,
                conversation_id=conversation_id,
                role=message.role,
                content=message.content,
                created_at=message.created_at,
                updated_at=now,
                deleted_at=None,
                expires_at=conv.expires_at,
            )
            sess.add(msg_row)
            conv.updated_at = now
            self._sync_fts(
                sess,
                entity_type="message",
                entity_id=msg_row.id,
                title=conv.title,
                body=msg_row.content,
            )
            return Message(
                id=msg_row.id,
                conversation_id=msg_row.conversation_id,
                role=msg_row.role,
                content=msg_row.content,
                created_at=msg_row.created_at,
                updated_at=msg_row.updated_at,
            )

    @staticmethod
    def _conversation_to_model(sess: Session, row: ConversationRow) -> Conversation:
        msgs = sess.execute(
            select(MessageRow)
            .where(MessageRow.conversation_id == row.id, MessageRow.deleted_at.is_(None))
            .order_by(MessageRow.created_at.asc())
        ).scalars()
        return Conversation(
            id=row.id,
            schema_version=row.schema_version,
            version=row.version,
            title=row.title,
            created_at=row.created_at,
            updated_at=row.updated_at,
            deleted_at=row.deleted_at,
            expires_at=row.expires_at,
            messages=[
                Message(
                    id=m.id,
                    conversation_id=m.conversation_id,
                    role=m.role,
                    content=m.content,
                    created_at=m.created_at,
                    updated_at=m.updated_at,
                )
                for m in msgs
            ],
        )

    def get_conversation(self, conversation_id: str) -> Conversation:
        with self.db.session() as sess:
            row = sess.execute(
                select(ConversationRow).where(
                    ConversationRow.id == conversation_id,
                    ConversationRow.deleted_at.is_(None),
                )
            ).scalar_one_or_none()
            if row is None:
                raise RecordNotFoundError("conversation", conversation_id)
            sess.flush()
            return self._conversation_to_model(sess, row)

    def hard_delete_conversation(self, conversation_id: str) -> None:
        """Delete conversation and CASCADE delete all owned messages + FTS entries."""
        with self.db.session() as sess:
            row = sess.execute(
                select(ConversationRow).where(ConversationRow.id == conversation_id)
            ).scalar_one_or_none()
            if row is None:
                raise RecordNotFoundError("conversation", conversation_id)
            msg_ids = list(
                sess.execute(
                    select(MessageRow.id).where(MessageRow.conversation_id == conversation_id)
                ).scalars()
            )
            for mid in msg_ids:
                self._delete_fts(sess, entity_type="message", entity_id=mid)
            self._unlink_all(sess, entity_type="conversation", entity_id=conversation_id)
            sess.delete(row)

    # ------------------------------------------------------------------
    # Workflows & Memory Facts
    # ------------------------------------------------------------------
    def create_workflow(self, workflow: WorkflowDefinition) -> WorkflowDefinition:
        now = utc_now()
        exp = self._default_expiry(now, self.retention.workflows_ttl_days, workflow.expires_at)
        with self.db.session() as sess:
            row = WorkflowRow(
                id=workflow.id,
                schema_version=workflow.schema_version,
                version=1,
                name=workflow.name,
                description=workflow.description,
                definition_json=json.dumps(workflow.definition, ensure_ascii=False),
                is_active=workflow.is_active,
                created_at=workflow.created_at,
                updated_at=now,
                deleted_at=workflow.deleted_at,
                expires_at=exp,
            )
            sess.add(row)
            self._record_history(
                sess,
                entity_type="workflow",
                entity_id=row.id,
                version=1,
                operation="create",
                snapshot={"id": row.id, "name": row.name, "definition": workflow.definition},
            )
            return WorkflowDefinition(
                id=row.id,
                name=row.name,
                description=row.description,
                definition=workflow.definition,
                is_active=row.is_active,
                created_at=row.created_at,
                updated_at=row.updated_at,
                expires_at=row.expires_at,
            )

    def list_workflows(self) -> list[WorkflowDefinition]:
        with self.db.session() as sess:
            rows = sess.execute(
                select(WorkflowRow).where(WorkflowRow.deleted_at.is_(None))
            ).scalars()
            return [
                WorkflowDefinition(
                    id=r.id,
                    name=r.name,
                    description=r.description,
                    definition=json.loads(r.definition_json),
                    is_active=r.is_active,
                    created_at=r.created_at,
                    updated_at=r.updated_at,
                    expires_at=r.expires_at,
                )
                for r in rows
            ]

    def create_memory_fact(self, fact: MemoryFact) -> MemoryFact:
        now = utc_now()
        exp = self._default_expiry(now, self.retention.memory_ttl_days, fact.expires_at)
        with self.db.session() as sess:
            row = MemoryFactRow(
                id=fact.id,
                schema_version=fact.schema_version,
                version=1,
                subject=fact.subject,
                fact_text=fact.fact_text,
                source=fact.source,
                confidence=fact.confidence,
                created_at=fact.created_at,
                updated_at=now,
                deleted_at=fact.deleted_at,
                expires_at=exp,
            )
            sess.add(row)
            self._record_history(
                sess,
                entity_type="memory",
                entity_id=row.id,
                version=1,
                operation="create",
                snapshot={"id": row.id, "subject": row.subject, "fact_text": row.fact_text},
            )
            return MemoryFact(
                id=row.id,
                subject=row.subject,
                fact_text=row.fact_text,
                source=row.source,
                confidence=row.confidence,
                created_at=row.created_at,
                updated_at=row.updated_at,
                expires_at=row.expires_at,
            )

    def list_memory_facts(self, *, subject: str | None = None) -> list[MemoryFact]:
        with self.db.session() as sess:
            stmt = select(MemoryFactRow).where(MemoryFactRow.deleted_at.is_(None))
            if subject is not None:
                stmt = stmt.where(MemoryFactRow.subject == subject)
            return [
                MemoryFact(
                    id=r.id,
                    subject=r.subject,
                    fact_text=r.fact_text,
                    source=r.source,
                    confidence=r.confidence,
                    created_at=r.created_at,
                    updated_at=r.updated_at,
                    expires_at=r.expires_at,
                )
                for r in sess.execute(stmt).scalars()
            ]

    # ------------------------------------------------------------------
    # Peer Links, History & Full-Text Search (FTS5)
    # ------------------------------------------------------------------
    def link_entities(
        self,
        source_type: str,
        source_id: str,
        target_type: str,
        target_id: str,
        *,
        link_kind: str = "related",
    ) -> str:
        link_id = new_id()
        with self.db.session() as sess:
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
        return link_id

    def get_links(self, entity_type: str, entity_id: str) -> list[dict[str, str]]:
        with self.db.session() as sess:
            rows = sess.execute(
                select(EntityLinkRow).where(
                    ((EntityLinkRow.source_type == entity_type) & (EntityLinkRow.source_id == entity_id))
                    | ((EntityLinkRow.target_type == entity_type) & (EntityLinkRow.target_id == entity_id))
                )
            ).scalars()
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

    def get_history(self, entity_type: str, entity_id: str) -> list[dict[str, Any]]:
        with self.db.session() as sess:
            rows = sess.execute(
                select(RecordHistoryRow)
                .where(
                    RecordHistoryRow.entity_type == entity_type,
                    RecordHistoryRow.entity_id == entity_id,
                )
                .order_by(RecordHistoryRow.version.asc(), RecordHistoryRow.changed_at.asc())
            ).scalars()
            return [
                {
                    "version": r.version,
                    "operation": r.operation,
                    "changed_by": r.changed_by,
                    "changed_at": r.changed_at.isoformat(),
                    "snapshot": json.loads(r.snapshot_json),
                }
                for r in rows
            ]

    def search(
        self,
        query: str,
        *,
        entity_types: list[str] | None = None,
        limit: int = 20,
    ) -> list[SearchHit]:
        """Full-text search across notes, tasks, and messages using SQLite FTS5."""
        cleaned = query.strip()
        if not cleaned:
            return []

        with self._observe("fts_search") as scope:
            sql = """
                SELECT entity_type, entity_id, title,
                       snippet(search_fts, 3, '[', ']', '...', 12) AS snippet,
                       bm25(search_fts) AS rank
                FROM search_fts
                WHERE search_fts MATCH :q
            """
            params: dict[str, Any] = {"q": cleaned, "limit": limit}
            if entity_types:
                placeholders = ", ".join(f":t{idx}" for idx in range(len(entity_types)))
                sql += f" AND entity_type IN ({placeholders})"
                for idx, et in enumerate(entity_types):
                    params[f"t{idx}"] = et
            sql += " ORDER BY rank LIMIT :limit"

            with self.db.session() as sess:
                rows = sess.execute(text(sql), params).fetchall()
                hits = [
                    SearchHit(
                        entity_type=row[0],
                        entity_id=row[1],
                        title=row[2],
                        snippet=row[3],
                        rank=float(row[4]),
                    )
                    for row in rows
                ]
            if scope is not None:
                scope.record(
                    "fts_search.completed",
                    metadata={"query": cleaned, "hit_count": len(hits)},
                )
            return hits

    # ------------------------------------------------------------------
    # TTL / Retention Preview & Safe Purge
    # ------------------------------------------------------------------
    def preview_expiring(
        self, *, within_days: int = 7, as_of: datetime | None = None
    ) -> list[dict[str, Any]]:
        """List records scheduled to expire or be purged within `within_days`."""
        now = ensure_tz_aware(as_of, "UTC") if as_of else utc_now()
        horizon = now + timedelta(days=within_days)
        results: list[dict[str, Any]] = []

        with self.db.session() as sess:
            for label, model_cls in (
                ("note", NoteRow),
                ("task", TaskRow),
                ("event", EventRow),
                ("conversation", ConversationRow),
                ("workflow", WorkflowRow),
                ("memory", MemoryFactRow),
            ):
                rows = sess.execute(
                    select(model_cls).where(
                        model_cls.expires_at.is_not(None),
                        model_cls.expires_at <= horizon,
                    )
                ).scalars()
                for row in rows:
                    results.append(
                        {
                            "entity_type": label,
                            "entity_id": row.id,
                            "reason": "expires_at",
                            "expires_at": row.expires_at.isoformat(),
                        }
                    )

            if self.retention.soft_deleted_ttl_days is not None:
                cutoff_horizon = horizon - timedelta(days=self.retention.soft_deleted_ttl_days)
                for label, model_cls in (
                    ("note", NoteRow),
                    ("task", TaskRow),
                    ("event", EventRow),
                    ("conversation", ConversationRow),
                ):
                    rows = sess.execute(
                        select(model_cls).where(
                            model_cls.deleted_at.is_not(None),
                            model_cls.deleted_at <= cutoff_horizon,
                        )
                    ).scalars()
                    for row in rows:
                        purge_at = row.deleted_at + timedelta(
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

    def purge_expired(self, *, as_of: datetime | None = None) -> dict[str, int]:
        """Safely delete expired records and clean up FTS + peer links."""
        now = ensure_tz_aware(as_of, "UTC") if as_of else utc_now()
        purged_counts: dict[str, int] = {}

        with self.db.session() as sess:
            soft_cutoff = (
                now - timedelta(days=self.retention.soft_deleted_ttl_days)
                if self.retention.soft_deleted_ttl_days is not None
                else None
            )
            for label, model_cls, has_fts in (
                ("note", NoteRow, True),
                ("task", TaskRow, True),
                ("event", EventRow, False),
                ("conversation", ConversationRow, False),
                ("workflow", WorkflowRow, False),
                ("memory", MemoryFactRow, False),
            ):
                cond = model_cls.expires_at.is_not(None) & (model_cls.expires_at <= now)
                if soft_cutoff is not None:
                    cond = cond | (
                        model_cls.deleted_at.is_not(None) & (model_cls.deleted_at <= soft_cutoff)
                    )
                rows = list(sess.execute(select(model_cls).where(cond)).scalars())
                for row in rows:
                    if has_fts:
                        self._delete_fts(sess, entity_type=label, entity_id=row.id)
                    if label == "conversation":
                        msg_ids = list(
                            sess.execute(
                                select(MessageRow.id).where(MessageRow.conversation_id == row.id)
                            ).scalars()
                        )
                        for mid in msg_ids:
                            self._delete_fts(sess, entity_type="message", entity_id=mid)
                    self._unlink_all(sess, entity_type=label, entity_id=row.id)
                    sess.delete(row)
                purged_counts[label] = len(rows)

        return purged_counts

    # ------------------------------------------------------------------
    # Idempotency Cache & Hook Delivery Logs (Milestone 3)
    # ------------------------------------------------------------------
    def get_idempotency_record(self, key: str) -> dict[str, Any] | None:
        with self.db.session() as sess:
            row = sess.execute(
                select(IdempotencyRecordRow).where(IdempotencyRecordRow.key == key)
            ).scalar_one_or_none()
            if row is None:
                return None
            return {
                "key": row.key,
                "method": row.method,
                "path": row.path,
                "request_hash": row.request_hash,
                "status_code": row.status_code,
                "response": json.loads(row.response_json),
            }

    def save_idempotency_record(
        self,
        *,
        key: str,
        method: str,
        path: str,
        request_hash: str,
        status_code: int,
        response: Any,
    ) -> None:
        with self.db.session() as sess:
            existing = sess.execute(
                select(IdempotencyRecordRow).where(IdempotencyRecordRow.key == key)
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

    def record_hook_delivery(
        self,
        *,
        hook_name: str,
        event_type: str,
        payload: dict[str, Any],
        status: str,
        detail: str = "",
    ) -> str:
        delivery_id = new_id()
        with self.db.session() as sess:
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
        return delivery_id

    def list_hook_deliveries(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self.db.session() as sess:
            rows = sess.execute(
                select(HookDeliveryRow)
                .order_by(HookDeliveryRow.delivered_at.desc())
                .limit(limit)
            ).scalars()
            return [
                {
                    "id": r.id,
                    "hook_name": r.hook_name,
                    "event_type": r.event_type,
                    "payload": json.loads(r.payload_json),
                    "status": r.status,
                    "detail": r.detail,
                    "delivered_at": r.delivered_at.isoformat(),
                }
                for r in rows
            ]
