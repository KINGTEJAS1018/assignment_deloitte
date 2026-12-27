"""Invalidation-aware SQLite response cache preventing stale reads."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from assistant.db.models import CacheEntryRow, EventRow, NoteRow, TaskRow, utc_now


class CacheService:
    """Caches expensive responses tagged with TTL + underlying data mutation fingerprint."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    @staticmethod
    async def _data_epoch(sess: AsyncSession) -> int:
        """Compute a monotonic integer version from notes/tasks/events counts and latest update."""
        parts: list[int] = []
        for cls in (NoteRow, TaskRow, EventRow):
            count, latest = (
                await sess.execute(select(func.count(cls.id), func.max(cls.updated_at)))
            ).one()
            parts.append(int(count or 0))
            if latest is not None:
                dt = latest if latest.tzinfo else latest.replace(tzinfo=timezone.utc)
                parts.append(int(dt.timestamp() * 1_000_000))
            else:
                parts.append(0)
        return hash(tuple(parts)) & 0x7FFF_FFFF

    async def get(self, cache_key: str) -> Any | None:
        now = utc_now()
        async with self._sessions() as sess:
            epoch = await self._data_epoch(sess)
            row = (
                await sess.execute(select(CacheEntryRow).where(CacheEntryRow.cache_key == cache_key))
            ).scalar_one_or_none()
            if row is None:
                return None
            exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
            if exp <= now or row.data_version != epoch:
                return None
            return json.loads(row.value_json)

    async def set(
        self,
        cache_key: str,
        value: Any,
        *,
        namespace: str = "general",
        ttl_seconds: int = 300,
    ) -> None:
        now = utc_now()
        exp = now + timedelta(seconds=ttl_seconds)
        async with self._sessions() as sess:
            epoch = await self._data_epoch(sess)
            row = (
                await sess.execute(select(CacheEntryRow).where(CacheEntryRow.cache_key == cache_key))
            ).scalar_one_or_none()
            payload = json.dumps(value, ensure_ascii=False, default=str)
            if row is None:
                sess.add(
                    CacheEntryRow(
                        cache_key=cache_key,
                        namespace=namespace,
                        data_version=epoch,
                        value_json=payload,
                        expires_at=exp,
                        created_at=now,
                    )
                )
            else:
                row.namespace = namespace
                row.data_version = epoch
                row.value_json = payload
                row.expires_at = exp
            await sess.commit()
