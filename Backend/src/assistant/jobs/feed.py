"""Single live progress feed carrying concurrent job, upload, schedule, and stream updates."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any


class LiveProgressFeed:
    """In-process pub-sub progress stream for background jobs, uploads, and streams."""

    def __init__(self, *, max_history: int = 200) -> None:
        self._history: deque[dict[str, Any]] = deque(maxlen=max_history)
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    def publish(
        self,
        kind: str,
        entity_id: str,
        status: str,
        *,
        detail: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        event = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "kind": kind,
            "entity_id": entity_id,
            "status": status,
            "detail": detail or {},
        }
        self._history.append(event)
        for queue in list(self._subscribers):
            if not queue.full():
                queue.put_nowait(event)
        return event

    def recent(self, *, limit: int = 50) -> list[dict[str, Any]]:
        return list(self._history)[-limit:]

    @asynccontextmanager
    async def subscribe(self) -> AsyncIterator[asyncio.Queue[dict[str, Any]]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=200)
        self._subscribers.add(queue)
        try:
            yield queue
        finally:
            self._subscribers.discard(queue)
