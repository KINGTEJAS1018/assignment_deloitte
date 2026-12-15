"""Synthetic seed data loader aligned with seed_data_info.pdf (Meera Iyer / Lumora Systems)."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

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
from assistant.data.repositories import AssistantStore

IST = ZoneInfo("Asia/Kolkata")


def load_lumora_seed_data(store: AssistantStore) -> dict[str, int]:
    """Load idempotent synthetic seed data for Meera Iyer (Lumora Systems, March 2026)."""
    if store.list_notes(include_deleted=True):
        return {"skipped": 1}

    note_alpha = store.create_note(
        Note(
            id="seed-note-alpha-charter",
            title="Project Alpha — Orion Warehouse Cutover",
            content=(
                "Orion warehouse cutover checklist for Lumora Systems.\n"
                "कल सुबह 9:30 IST तक vendor sign-off और ₹45,000 cap confirm करना है."
            ),
            tags=["alpha", "orion", "cutover"],
            rel_path="notes/alpha-charter.md",
        ),
        project_ref="alpha",
        changed_by="seed",
    )
    store.create_note(
        Note(
            id="seed-note-alpha-copy",
            title="Project Alpha — Orion Warehouse Cutover (draft-copy)",
            content="Older draft copy before March 2026 vendor cap update.",
            tags=["alpha", "draft"],
            rel_path="notes/alpha-charter-copy.md",
        ),
        project_ref="alpha",
        changed_by="seed",
    )
    note_beacon = store.create_note(
        Note(
            id="seed-note-beacon-pilot",
            title="Project Beacon — Helio Foods Demand Pilot",
            content="Weekly demand forecasting pilot metrics for Helio Foods Bengaluru.",
            tags=["beacon", "helio-foods"],
            rel_path="notes/beacon-pilot.md",
        ),
        project_ref="beacon",
        changed_by="seed",
    )

    task_cutover = store.create_task(
        Task(
            id="seed-task-orion-signoff",
            title="Confirm Orion warehouse cutover sign-off",
            description="Verify vendor cap (INR 45,000) and IST cutover window with Priya/Ananya.",
            status=TaskStatus.OPEN,
            priority=1,
            due_at=datetime(2026, 3, 5, 9, 30, tzinfo=IST),
        ),
        project_ref="alpha",
        changed_by="seed",
    )
    store.create_task(
        Task(
            id="seed-task-beacon-metrics",
            title="Review Helio Foods Beacon forecast accuracy",
            description="Compare March 2026 baseline vs pilot demand numbers.",
            status=TaskStatus.IN_PROGRESS,
            priority=2,
            due_at=datetime(2026, 3, 7, 17, 0, tzinfo=IST),
        ),
        project_ref="beacon",
        changed_by="seed",
    )

    event_handover = store.create_event(
        CalendarEvent(
            id="seed-event-beacon-handover",
            title="Helio Foods Beacon Pilot Handover",
            description="Cross-timezone review between Bengaluru (IST) and London.",
            timezone="Asia/Kolkata",
            start_at=datetime(2026, 3, 4, 23, 0, tzinfo=IST),
            end_at=datetime(2026, 3, 5, 0, 30, tzinfo=IST),
        ),
        project_ref="beacon",
        changed_by="seed",
    )

    conv = store.create_conversation(
        Conversation(
            id="seed-conv-alpha-prep",
            title="Alpha Cutover & Beacon Prep",
            expires_at=datetime(2026, 4, 15, 0, 0, tzinfo=IST),
            messages=[
                Message(
                    id="seed-msg-1",
                    conversation_id="seed-conv-alpha-prep",
                    role="user",
                    content="Remind me what we decided for the Orion warehouse cutover cap.",
                ),
                Message(
                    id="seed-msg-2",
                    conversation_id="seed-conv-alpha-prep",
                    role="assistant",
                    content="The Orion warehouse vendor cap is INR 45,000 ahead of the March 5 IST sign-off.",
                ),
            ],
        ),
        changed_by="seed",
    )

    store.create_workflow(
        WorkflowDefinition(
            id="seed-wf-morning-brief",
            name="Lumora Morning Briefing",
            description="Summarize open Alpha/Beacon tasks and IST calendar events.",
            definition={"steps": ["fetch_events", "fetch_tasks", "summarize"]},
        )
    )
    store.create_memory_fact(
        MemoryFact(
            id="seed-mem-timezone",
            subject="Meera Iyer",
            fact_text="Primary working timezone is Asia/Kolkata (IST) at Lumora Systems, Bengaluru.",
            source="profile/settings-profiles.json",
            confidence=1.0,
        )
    )

    store.link_entities("note", note_alpha.id, "task", task_cutover.id, link_kind="tracks")
    store.link_entities("note", note_beacon.id, "event", event_handover.id, link_kind="prepares")

    return {
        "notes": 3,
        "tasks": 2,
        "events": 1,
        "conversations": 1,
        "messages": len(conv.messages),
        "workflows": 1,
        "memory_facts": 1,
        "links": 2,
    }
