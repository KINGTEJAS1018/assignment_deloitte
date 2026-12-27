"""Isolated transport-agnostic TaskService and NoteService."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from assistant.db.repositories import AssistantRepository, MergeOutcome
from assistant.services.hooks import EventHookBus


class TaskService:
    """Business rules and lifecycle hooks for tasks."""

    def __init__(self, repo: AssistantRepository, hooks: EventHookBus | None = None) -> None:
        self._repo = repo
        self._hooks = hooks

    async def create(
        self,
        *,
        title: str,
        task_id: str | None = None,
        description: str = "",
        status: str = "open",
        priority: int = 3,
        due_at: datetime | None = None,
        changed_by: str = "service",
    ) -> dict[str, Any]:
        task = await self._repo.create_task(
            task_id=task_id,
            title=title,
            description=description,
            status=status,
            priority=priority,
            due_at=due_at,
            changed_by=changed_by,
        )
        if self._hooks:
            await self._hooks.emit("task.created", {"id": task["id"], "title": task["title"]})
        return task

    async def get(self, task_id: str, *, include_deleted: bool = False) -> dict[str, Any]:
        return await self._repo.get_task(task_id, include_deleted=include_deleted)

    async def list(self, *, status: str | None = None, **query: Any) -> Any:
        return await self._repo.list_tasks(status=status, **query)

    async def update(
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
        changed_by: str = "service",
    ) -> MergeOutcome:
        res = await self._repo.update_task(
            task_id,
            expected_version=expected_version,
            title=title,
            description=description,
            status=status,
            priority=priority,
            due_at=due_at,
            on_conflict=on_conflict,
            changed_by=changed_by,
        )
        if self._hooks:
            ev = "task.completed" if res.record["status"] == "completed" else "task.updated"
            await self._hooks.emit(ev, {"id": res.record["id"], "version": res.record["version"]})
        return res

    async def delete(self, task_id: str, *, changed_by: str = "service") -> dict[str, Any]:
        deleted = await self._repo.soft_delete_task(task_id, changed_by=changed_by)
        if self._hooks:
            await self._hooks.emit("task.deleted", {"id": deleted["id"]})
        return deleted

    async def restore(self, task_id: str, *, changed_by: str = "service") -> dict[str, Any]:
        restored = await self._repo.restore_task(task_id, changed_by=changed_by)
        if self._hooks:
            await self._hooks.emit("task.restored", {"id": restored["id"]})
        return restored


class NoteService:
    """Business rules, history, restore, and search for notes."""

    def __init__(self, repo: AssistantRepository) -> None:
        self._repo = repo

    async def create(
        self,
        *,
        title: str,
        content: str = "",
        tags: list[str] | None = None,
        rel_path: str | None = None,
        changed_by: str = "service",
    ) -> dict[str, Any]:
        return await self._repo.create_note(
            title=title,
            content=content,
            tags=tags,
            rel_path=rel_path,
            changed_by=changed_by,
        )

    async def get(self, note_id: str) -> dict[str, Any]:
        return await self._repo.get_note(note_id)

    async def list(self, **query: Any) -> Any:
        return await self._repo.list_notes(**query)

    async def update(
        self,
        note_id: str,
        *,
        expected_version: int,
        title: str | None = None,
        content: str | None = None,
        tags: list[str] | None = None,
        on_conflict: str = "auto_merge",
        changed_by: str = "service",
    ) -> MergeOutcome:
        return await self._repo.update_note(
            note_id,
            expected_version=expected_version,
            title=title,
            content=content,
            tags=tags,
            on_conflict=on_conflict,
            changed_by=changed_by,
        )

    async def delete(self, note_id: str, *, changed_by: str = "service") -> dict[str, Any]:
        return await self._repo.soft_delete_note(note_id, changed_by=changed_by)

    async def restore(self, note_id: str, *, changed_by: str = "service") -> dict[str, Any]:
        return await self._repo.restore_note(note_id, changed_by=changed_by)

    async def history(self, note_id: str) -> list[dict[str, Any]]:
        return await self._repo.get_history("note", note_id)

    async def restore_version(
        self, note_id: str, target_version: int, *, changed_by: str = "service"
    ) -> dict[str, Any]:
        return await self._repo.restore_note_version(note_id, target_version, changed_by=changed_by)

    async def search(self, query: str, *, limit: int = 20) -> list[dict[str, Any]]:
        return await self._repo.search(query, limit=limit)
