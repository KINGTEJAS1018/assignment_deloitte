"""Local event hook bus with persistent delivery audit log."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from assistant.data.repositories import AssistantStore

HookCallback = Callable[[str, dict[str, Any]], None]


class EventHookBus:
    """Dispatches task/event lifecycle notifications to registered local hooks."""

    def __init__(self, store: AssistantStore) -> None:
        self._store = store
        self._hooks: list[tuple[str, HookCallback]] = []

    def register(self, name: str, callback: HookCallback) -> None:
        self._hooks.append((name, callback))

    def emit(self, event_type: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
        deliveries: list[dict[str, Any]] = []
        for hook_name, callback in self._hooks:
            status = "succeeded"
            detail = ""
            try:
                callback(event_type, payload)
            except Exception as exc:  # Hooks must never break core state transitions
                status = "failed"
                detail = str(exc)
            delivery_id = self._store.record_hook_delivery(
                hook_name=hook_name,
                event_type=event_type,
                payload=payload,
                status=status,
                detail=detail,
            )
            deliveries.append(
                {
                    "id": delivery_id,
                    "hook_name": hook_name,
                    "event_type": event_type,
                    "status": status,
                }
            )
        return deliveries

    def list_deliveries(self, *, limit: int = 50) -> list[dict[str, Any]]:
        return self._store.list_hook_deliveries(limit=limit)
