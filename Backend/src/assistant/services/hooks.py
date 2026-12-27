"""Local event hook bus with SQLite delivery audit log."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from assistant.db.repositories import AssistantRepository

HookCallback = Callable[[str, dict[str, Any]], None]


class EventHookBus:
    """Dispatches task/event lifecycle notifications to local hooks."""

    def __init__(self, repo: AssistantRepository) -> None:
        self._repo = repo
        self._hooks: list[tuple[str, HookCallback]] = []

    def register(self, name: str, callback: HookCallback) -> None:
        self._hooks.append((name, callback))

    async def emit(self, event_type: str, payload: dict[str, Any]) -> None:
        for hook_name, callback in self._hooks:
            status = "succeeded"
            detail = ""
            try:
                callback(event_type, payload)
            except Exception as exc:
                status = "failed"
                detail = str(exc)
            await self._repo.record_hook_delivery(
                hook_name=hook_name,
                event_type=event_type,
                payload=payload,
                status=status,
                detail=detail,
            )

    async def list_deliveries(self, *, limit: int = 50) -> list[dict[str, Any]]:
        return await self._repo.list_hook_deliveries(limit=limit)
