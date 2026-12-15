"""Automated offline tests for Milestone 2: SQLite Data Layer."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from assistant.core.errors import MergeConflictError, RecordNotFoundError
from assistant.core.models import (
    CalendarEvent,
    Conversation,
    MemoryFact,
    Message,
    Note,
    Task,
    TaskStatus,
    WorkflowDefinition,
)
from assistant.data import (
    AssistantStore,
    DatabaseManager,
    RetentionPolicy,
    downgrade_to,
    get_current_schema_version,
    upgrade_to,
)
from assistant.data.seed import load_lumora_seed_data


@pytest.fixture()
def store(tmp_path: Path) -> AssistantStore:
    db = DatabaseManager(tmp_path / "test_assistant.db")
    s = AssistantStore(db)
    yield s
    db.dispose()


def test_migrations_upgrade_downgrade_and_data_backfill(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "mig.db")
    try:
        assert upgrade_to(db, 2) == 2
        with db.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO notes (id, schema_version, version, title, content, tags_json, created_at, updated_at) "
                    "VALUES ('n1', 1, 1, 'Legacy', 'First line summary\nSecond line', '[]', '2026-03-01T00:00:00Z', '2026-03-01T00:00:00Z')"
                )
            )

        # Migration 3 adds summary column and backfills existing rows
        assert upgrade_to(db, 3) == 3
        with db.engine.begin() as conn:
            summary = conn.execute(text("SELECT summary FROM notes WHERE id = 'n1'")).scalar_one()
        assert summary == "First line summary"

        # Downgrade back to v2 and verify summary column removed cleanly
        assert downgrade_to(db, 2) == 2
        assert get_current_schema_version(db) == 2
        with db.engine.begin() as conn:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(notes)")).fetchall()}
        assert "summary" not in cols
    finally:
        db.dispose()


def test_crud_across_all_six_entity_types(store: AssistantStore) -> None:
    note = store.create_note(Note(title="M2 Note", content="Hello SQLite", tags=["m2"]))
    task = store.create_task(Task(title="Ship M2", description="Write repositories", priority=1))
    ist = ZoneInfo("Asia/Kolkata")
    event = store.create_event(
        CalendarEvent(
            title="IST Sync",
            timezone="Asia/Kolkata",
            start_at=datetime(2026, 3, 4, 10, 0, tzinfo=ist),
            end_at=datetime(2026, 3, 4, 11, 0, tzinfo=ist),
        )
    )
    conv = store.create_conversation(
        Conversation(
            title="M2 Chat",
            messages=[Message(conversation_id="c1", role="user", content="Ping")],
        )
    )
    wf = store.create_workflow(WorkflowDefinition(name="Daily Digest", definition={"steps": ["a"]}))
    mem = store.create_memory_fact(MemoryFact(subject="Meera", fact_text="Works in Bengaluru"))

    assert store.get_note(note.id).title == "M2 Note"
    assert store.get_task(task.id).priority == 1
    assert len(store.list_events()) == 1 and store.list_events()[0].id == event.id
    assert len(store.get_conversation(conv.id).messages) == 1
    assert len(store.list_workflows()) == 1 and store.list_workflows()[0].id == wf.id
    assert len(store.list_memory_facts(subject="Meera")) == 1 and store.list_memory_facts()[0].id == mem.id


def test_link_deletion_rules_cascade_vs_unlink(store: AssistantStore) -> None:
    note = store.create_note(Note(title="Linked Note", content="Context"))
    task = store.create_task(Task(title="Linked Task", description="Action"))
    store.link_entities("note", note.id, "task", task.id, link_kind="tracks")
    assert len(store.get_links("note", note.id)) == 1

    # Deleting task unlinks peer edge without deleting note
    store.hard_delete_task(task.id)
    assert store.get_note(note.id).id == note.id
    assert store.get_links("note", note.id) == []

    # Deleting conversation CASCADE-deletes its messages and FTS entries
    conv = store.create_conversation(
        Conversation(
            title="Ephemeral Chat",
            messages=[Message(conversation_id="x", role="user", content="CascadeTokenXYZ")],
        )
    )
    assert len(store.search("CascadeTokenXYZ")) == 1
    store.hard_delete_conversation(conv.id)
    with pytest.raises(RecordNotFoundError):
        store.get_conversation(conv.id)
    assert store.search("CascadeTokenXYZ") == []


def test_fts5_unified_search_across_notes_tasks_and_messages(store: AssistantStore) -> None:
    load_lumora_seed_data(store)
    hits = store.search("Orion")
    types = {h.entity_type for h in hits}
    assert {"note", "task", "message"}.issubset(types)

    # UTF-8 mixed-script search
    hindi_hits = store.search("सुबह")
    assert any(h.entity_type == "note" for h in hindi_hits)


def test_concurrent_git_style_merge_and_version_restore(store: AssistantStore) -> None:
    note = store.create_note(
        Note(title="Shared Plan", content="Initial line", tags=["base"]),
        changed_by="meera",
    )
    # Writer A updates content at v1 -> becomes v2
    r1 = store.update_note(
        note.id,
        expected_version=1,
        content="Writer A line",
        tags=["base", "a-tag"],
        changed_by="writer_a",
    )
    assert r1.had_conflict is False
    assert r1.record.version == 2

    # Writer B updates from stale v1: non-conflicting tag union-merges, conflicting content keeps both!
    r2 = store.update_note(
        note.id,
        expected_version=1,
        content="Writer B line",
        tags=["base", "b-tag"],
        changed_by="writer_b",
    )
    assert r2.had_conflict is True
    assert r2.conflicted_fields == ["content"]
    assert "<<<<<<< current (v2)" in r2.record.content
    assert "Writer A line" in r2.record.content
    assert "Writer B line" in r2.record.content
    assert set(r2.record.tags) == {"base", "a-tag", "b-tag"}

    # Strict mode raises MergeConflictError on overlapping edit
    with pytest.raises(MergeConflictError):
        store.update_note(
            note.id,
            expected_version=1,
            content="Writer C",
            on_conflict="raise",
        )

    # Restore back to v1 cleanly
    restored = store.restore_note_version(note.id, 1, changed_by="meera")
    assert restored.content == "Initial line"
    assert restored.version == 4
    history = store.get_history("note", note.id)
    assert [h["operation"] for h in history] == ["create", "update", "merge", "restore"]


def test_soft_delete_restore_and_ttl_preview_purge(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "ttl.db")
    try:
        policy = RetentionPolicy(soft_deleted_ttl_days=7, notes_ttl_days=None)
        store = AssistantStore(db, retention=policy)
        now = datetime.now(UTC)

        expiring_note = store.create_note(
            Note(title="Temp Scrap", content="Old token", expires_at=now + timedelta(days=3))
        )
        soft_note = store.create_note(Note(title="Trash Note", content="Recoverable"))
        store.soft_delete_note(soft_note.id)

        # Soft-deleted note is hidden from default queries & FTS, but can be restored
        with pytest.raises(RecordNotFoundError):
            store.get_note(soft_note.id)
        assert store.search("Recoverable") == []
        assert store.restore_note(soft_note.id).title == "Trash Note"

        # Soft-delete again and verify preview_expiring & purge_expired
        store.soft_delete_note(soft_note.id)
        upcoming = store.preview_expiring(within_days=5, as_of=now)
        assert any(item["entity_id"] == expiring_note.id for item in upcoming)

        purged = store.purge_expired(as_of=now + timedelta(days=10))
        assert purged["note"] == 2
        assert store.list_notes(include_deleted=True) == []
    finally:
        db.dispose()
