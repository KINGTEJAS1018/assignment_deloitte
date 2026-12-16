"""Offline async tests for Milestone 2: SQLite, Alembic, FTS5, History, Merge, TTL."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine, text

from assistant.db import (
    AssistantRepository,
    RetentionPolicy,
    create_database_engine,
    create_session_factory,
    current_revision,
    downgrade_db,
    upgrade_db,
)
from assistant.db.seed import load_lumora_seed_data
from assistant.errors import ConflictError, NotFoundError


def test_alembic_upgrade_downgrade_and_backfill(tmp_path: Path) -> None:
    db_path = tmp_path / "mig.db"
    assert upgrade_db(db_path, "0001") == "0001"

    eng = create_engine(f"sqlite:///{db_path.as_posix()}")
    try:
        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO notes (id, version, title, content, tags_json, created_at, updated_at) "
                    "VALUES ('n1', 1, 'Legacy', 'First line\nSecond line', '[]', '2026-03-01T00:00:00Z', '2026-03-01T00:00:00Z')"
                )
            )
    finally:
        eng.dispose()

    assert upgrade_db(db_path, "0002") == "0002"
    eng2 = create_engine(f"sqlite:///{db_path.as_posix()}")
    try:
        with eng2.connect() as conn:
            assert conn.execute(text("SELECT summary FROM notes WHERE id = 'n1'")).scalar_one() == "First line"
    finally:
        eng2.dispose()

    assert downgrade_db(db_path, "0001") == "0001"
    assert current_revision(db_path) == "0001"
    assert upgrade_db(db_path, "head") == "0005"


@pytest.mark.asyncio
async def test_crud_all_six_entities_and_link_deletion_rules(tmp_path: Path) -> None:
    db_path = tmp_path / "m2.db"
    upgrade_db(db_path)
    engine = create_database_engine(db_path)
    repo = AssistantRepository(create_session_factory(engine))
    try:
        note = await repo.create_note(title="M2 Note", content="Hello async SQLite", tags=["m2"])
        task = await repo.create_task(title="Ship M2", description="Async repos", priority=1)
        ist = ZoneInfo("Asia/Kolkata")
        ev = await repo.create_event(
            title="IST Sync",
            timezone_name="Asia/Kolkata",
            start_at=datetime(2026, 3, 4, 10, 0, tzinfo=ist),
            end_at=datetime(2026, 3, 4, 11, 0, tzinfo=ist),
        )
        conv = await repo.create_conversation(
            title="M2 Chat",
            messages=[{"role": "user", "content": "CascadeTokenXYZ"}],
        )
        wf = await repo.create_workflow(name="Morning Brief", definition={"steps": ["events"]})
        mem = await repo.create_memory_fact(subject="Meera", fact_text="Timezone is Asia/Kolkata")

        assert len(await repo.list_notes()) == 1
        assert len(await repo.list_tasks()) == 1
        assert (await repo.get_event(ev["id"]))["title"] == "IST Sync"
        assert len((await repo.get_conversation(conv["id"]))["messages"]) == 1
        assert len(await repo.list_workflows()) == 1 and wf["name"] == "Morning Brief"
        assert len(await repo.list_memory_facts(subject="Meera")) == 1 and mem["subject"] == "Meera"

        # Peer link unlinks on task deletion without deleting linked note
        await repo.link_entities("note", note["id"], "task", task["id"], link_kind="tracks")
        assert len(await repo.get_links("note", note["id"])) == 1
        await repo.hard_delete_task(task["id"])
        assert await repo.get_links("note", note["id"]) == []
        assert (await repo.get_note(note["id"]))["title"] == "M2 Note"

        # Conversation -> Messages CASCADE delete clears FTS entries too
        assert len(await repo.search("CascadeTokenXYZ")) == 1
        await repo.hard_delete_conversation(conv["id"])
        with pytest.raises(NotFoundError):
            await repo.get_conversation(conv["id"])
        assert await repo.search("CascadeTokenXYZ") == []
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_fts5_seed_concurrent_merge_history_and_ttl(tmp_path: Path) -> None:
    db_path = tmp_path / "m2_features.db"
    upgrade_db(db_path)
    engine = create_database_engine(db_path)
    repo = AssistantRepository(
        create_session_factory(engine),
        retention=RetentionPolicy(soft_deleted_ttl_days=7),
    )
    try:
        await load_lumora_seed_data(repo)
        hits = await repo.search("Orion")
        assert {"note", "task", "message"}.issubset({h["entity_type"] for h in hits})
        assert any(h["entity_type"] == "note" for h in await repo.search("सुबह"))

        # Concurrent 3-way git-style merge + restore
        n = await repo.create_note(title="Shared", content="Base line", tags=["base"])
        await repo.update_note(n["id"], expected_version=1, content="Writer A", tags=["base", "a"])
        merged = await repo.update_note(
            n["id"], expected_version=1, content="Writer B", tags=["base", "b"]
        )
        assert merged.had_conflict is True
        assert "<<<<<<< current (v2)" in merged.record["content"]
        assert set(merged.record["tags"]) == {"base", "a", "b"}

        with pytest.raises(ConflictError):
            await repo.update_note(
                n["id"], expected_version=1, content="Writer C", on_conflict="raise"
            )

        restored = await repo.restore_note_version(n["id"], 1)
        assert restored["content"] == "Base line"
        assert [h["operation"] for h in await repo.get_history("note", n["id"])] == [
            "create",
            "update",
            "merge",
            "restore",
        ]

        # Soft-delete, restore, TTL preview & safe purge
        now = datetime.now(timezone.utc)
        temp_note = await repo.create_note(
            title="Expiring Scrap", content="Temporary", expires_at=now + timedelta(days=3)
        )
        trash = await repo.create_note(title="Trash Note", content="RecoverableToken")
        await repo.soft_delete_note(trash["id"])
        assert await repo.search("RecoverableToken") == []
        assert (await repo.restore_note(trash["id"]))["title"] == "Trash Note"

        await repo.soft_delete_note(trash["id"])
        upcoming = await repo.preview_expiring(within_days=5, as_of=now)
        assert any(item["entity_id"] == temp_note["id"] for item in upcoming)

        purged = await repo.purge_expired(as_of=now + timedelta(days=10))
        assert purged["note"] == 2
    finally:
        await engine.dispose()
