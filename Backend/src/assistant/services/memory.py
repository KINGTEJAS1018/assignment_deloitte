"""Shared transactional memory rules for HTTP, assistants and repository callers."""
from __future__ import annotations

import json
import math
import uuid
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from assistant.db.models import MemoryFactRow, M7RecordRow, utc_now
from assistant.errors import ConflictError, NotFoundError
from assistant.safety_context import guarded

class MemoryControlService:
    """User-controlled M7 long-term memory with provenance, deduplication, conflict detection, and deletion."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    @staticmethod
    def _clean(value: str, name: str, maximum: int) -> str:
        if not isinstance(value, str):
            raise ValueError(f"{name} must be text.")
        cleaned = " ".join(value.split())
        if not cleaned or len(cleaned) > maximum:
            raise ValueError(f"{name} must contain 1 to {maximum} characters.")
        return cleaned

    @staticmethod
    def _key(value: str) -> str:
        return " ".join(value.split()).casefold()

    @staticmethod
    def _confidence(value: float) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError("Confidence must be finite and between 0 and 1.")
        return float(value)

    @staticmethod
    def _fact(row: MemoryFactRow) -> dict[str, Any]:
        return {"id": row.id, "subject": row.subject, "fact_text": row.fact_text,
                "source": row.source, "confidence": row.confidence, "version": row.version}

    @classmethod
    def _conflicts(cls, rows: list[MemoryFactRow], fact: str) -> list[dict[str, Any]]:
        # Different text under the same subject is a potential conflict, not a semantic verdict.
        return [cls._fact(row) for row in rows if cls._key(row.fact_text) != cls._key(fact)]

    @staticmethod
    def _event(session: Any, row: MemoryFactRow, action: str, detail: dict[str, Any] | None = None) -> None:
        session.add(M7RecordRow(id=str(uuid.uuid4()), kind="memory_event", owner_id=row.id,
            payload=json.dumps({"action": action, "version": row.version, "subject": row.subject,
                "fact_text": row.fact_text, "source": row.source, "confidence": row.confidence,
                "detail": detail or {}, "timestamp": utc_now().isoformat()})))

    async def history(self, fact_id: str) -> dict[str, Any]:
        async with self._sessions() as session:
            fact = await session.get(MemoryFactRow, fact_id)
            if fact is None:
                raise NotFoundError("memory_fact", fact_id)
            rows = (await session.execute(select(M7RecordRow).where(
                M7RecordRow.kind == "memory_event", M7RecordRow.owner_id == fact_id
            ).order_by(M7RecordRow.created_at))).scalars().all()
            return {"id": fact_id, "deleted": fact.deleted_at is not None,
                    "events": [json.loads(row.payload) for row in rows]}

    async def search(self, query: str = "", *, limit: int = 50) -> list[dict[str, Any]]:
        """Search active facts with their provenance for user review."""
        needle = query.strip().casefold()
        async with self._sessions() as sess:
            rows = (await sess.execute(select(MemoryFactRow).where(
                MemoryFactRow.deleted_at.is_(None)
            ).order_by(MemoryFactRow.updated_at.desc()))).scalars().all()
        return [{"id": row.id, "subject": row.subject, "fact_text": row.fact_text,
                 "source": row.source, "confidence": row.confidence, "version": row.version,
                 "created_at": row.created_at.isoformat(), "updated_at": row.updated_at.isoformat()}
                for row in rows if not needle or needle in row.subject.casefold()
                or needle in row.fact_text.casefold()][:limit]

    @guarded("memory:edit")
    async def edit(self, fact_id: str, *, expected_version: int,
                   subject: str | None = None, fact_text: str | None = None,
                   confidence: float | None = None) -> dict[str, Any]:
        if isinstance(expected_version, bool) or not isinstance(expected_version, int) or expected_version < 1:
            raise ValueError("Expected version must be a positive integer.")
        if subject is not None:
            subject = self._clean(subject, "Subject", 250)
        if fact_text is not None:
            fact_text = self._clean(fact_text, "Fact", 2000)
        if confidence is not None:
            confidence = self._confidence(confidence)
        async with self._sessions() as sess:
            # Acquire SQLite's writer reservation before reading. All writers below use it.
            await sess.execute(text("BEGIN IMMEDIATE"))
            row = await sess.get(MemoryFactRow, fact_id)
            if row is None or row.deleted_at is not None:
                raise NotFoundError("memory_fact", fact_id)
            if row.version != expected_version:
                raise ConflictError("Memory fact was changed; reload before editing.",
                                    details={"current_version": row.version})
            new_subject = subject if subject is not None else row.subject
            new_fact = fact_text if fact_text is not None else row.fact_text
            active = (await sess.execute(select(MemoryFactRow).where(
                MemoryFactRow.deleted_at.is_(None), MemoryFactRow.id != fact_id))).scalars().all()
            related = [r for r in active if self._key(r.subject) == self._key(new_subject)]
            duplicate = next((r for r in related if self._key(r.fact_text) == self._key(new_fact)), None)
            if duplicate:
                raise ConflictError("Edit would duplicate an existing memory fact.",
                                    details={"duplicate_id": duplicate.id})
            conflicts = self._conflicts(related, new_fact)
            new_confidence = confidence if confidence is not None else row.confidence
            if (new_subject, new_fact, new_confidence) == (row.subject, row.fact_text, row.confidence):
                return {**self._fact(row), "action": "unchanged", "conflicts": conflicts}
            self._event(sess, row, "before_edit")
            row.subject, row.fact_text, row.confidence = new_subject, new_fact, new_confidence
            row.version += 1
            row.updated_at = utc_now()
            action = "edited_with_conflict" if conflicts else "edited"
            self._event(sess, row, action, {"conflicts": conflicts})
            await sess.commit()
            return {**self._fact(row), "action": action, "conflicts": conflicts}

    @guarded("memory:create")
    async def remember(self, *, subject: str, fact_text: str, source: str = "user",
                       confidence: float = 0.9, fact_id: str | None = None) -> dict[str, Any]:
        clean_subj = self._clean(subject, "Subject", 250)
        clean_fact = self._clean(fact_text, "Fact", 2000)
        source = self._clean(source, "Source", 128)
        confidence = self._confidence(confidence)
        if fact_id is not None:
            fact_id = self._clean(fact_id, "Fact ID", 64)
        async with self._sessions() as sess:
            await sess.execute(text("BEGIN IMMEDIATE"))
            if fact_id is not None and await sess.get(MemoryFactRow, fact_id) is not None:
                raise ConflictError("Fact ID already exists; use the versioned edit operation.")
            rows = (await sess.execute(select(MemoryFactRow).where(MemoryFactRow.deleted_at.is_(None))
                .order_by(MemoryFactRow.created_at, MemoryFactRow.id))).scalars().all()
            related = [r for r in rows if self._key(r.subject) == self._key(clean_subj)]
            conflicts = self._conflicts(related, clean_fact)
            existing = next((r for r in related if self._key(r.fact_text) == self._key(clean_fact)), None)
            if existing:
                self._event(sess, existing, "before_merge")
                existing.confidence = max(existing.confidence, confidence)
                existing.source = source
                existing.version += 1
                existing.updated_at = utc_now()
                self._event(sess, existing, "merged", {"incoming_source": source, "conflicts": conflicts})
                await sess.commit()
                return {"action": "deduplicated", "fact": self._fact(existing), "conflicts": conflicts}
            now = utc_now()
            row = MemoryFactRow(id=fact_id or str(uuid.uuid4()), version=1, subject=clean_subj,
                fact_text=clean_fact, source=source, confidence=confidence, created_at=now, updated_at=now)
            sess.add(row)
            action = "stored_with_conflict" if conflicts else "created"
            self._event(sess, row, action, {"conflicts": conflicts})
            await sess.commit()
            return {"action": action, "fact": self._fact(row), "conflicts": conflicts}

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

    @guarded("memory:forget")
    async def forget(self, fact_id: str) -> dict[str, Any]:
        """Soft-delete a remembered fact under user control."""
        async with self._sessions() as sess:
            await sess.execute(text("BEGIN IMMEDIATE"))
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
            row.version += 1
            self._event(sess, row, "forgotten")
            await sess.commit()
            return {"deleted": True, "id": fact_id}
