"""Idempotent synthetic seed loader aligned with seed_data_info.pdf."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from assistant.db.repositories import AssistantRepository

IST = ZoneInfo("Asia/Kolkata")


async def load_lumora_seed_data(repo: AssistantRepository) -> dict[str, int]:
    """Populate synthetic Lumora Systems sample data (Meera Iyer, March 2026)."""
    existing_notes = await repo.list_notes(include_deleted=True)
    if existing_notes and (existing_notes.get("total", 0) if isinstance(existing_notes, dict) else len(existing_notes)):
        return {"skipped": 1}

    note_alpha = await repo.create_note(
        note_id="seed-note-alpha-charter",
        title="Project Alpha — Orion Warehouse Cutover",
        content=(
            "Orion warehouse cutover checklist for Lumora Systems.\n"
            "कल सुबह 9:30 IST तक vendor sign-off और ₹45,000 cap confirm करना है."
        ),
        tags=["alpha", "orion", "cutover"],
        rel_path="notes/alpha-charter.md",
        changed_by="seed",
    )
    await repo.create_note(
        note_id="seed-note-alpha-copy",
        title="Project Alpha — Orion Warehouse Cutover (draft-copy)",
        content="Older draft copy before March 2026 vendor cap update.",
        tags=["alpha", "draft"],
        rel_path="notes/alpha-charter-copy.md",
        changed_by="seed",
    )
    note_beacon = await repo.create_note(
        note_id="seed-note-beacon-pilot",
        title="Project Beacon — Helio Foods Demand Pilot",
        content="Weekly demand forecasting pilot metrics for Helio Foods Bengaluru.",
        tags=["beacon", "helio-foods"],
        rel_path="notes/beacon-pilot.md",
        changed_by="seed",
    )

    task_cutover = await repo.create_task(
        task_id="seed-task-orion-signoff",
        title="Confirm Orion warehouse cutover sign-off",
        description="Verify vendor cap (INR 45,000) and IST cutover window.",
        status="open",
        priority=1,
        due_at=datetime(2026, 3, 5, 9, 30, tzinfo=IST),
        changed_by="seed",
    )
    await repo.create_task(
        task_id="seed-task-beacon-metrics",
        title="Review Helio Foods Beacon forecast accuracy",
        description="Compare March 2026 baseline vs pilot demand numbers.",
        status="in_progress",
        priority=2,
        due_at=datetime(2026, 3, 7, 17, 0, tzinfo=IST),
        changed_by="seed",
    )

    event_handover = await repo.create_event(
        event_id="seed-event-beacon-handover",
        title="Helio Foods Beacon Pilot Handover",
        description="Cross-timezone review between Bengaluru (IST) and London.",
        timezone_name="Asia/Kolkata",
        start_at=datetime(2026, 3, 4, 23, 0, tzinfo=IST),
        end_at=datetime(2026, 3, 5, 0, 30, tzinfo=IST),
        changed_by="seed",
    )

    await repo.create_conversation(
        conversation_id="seed-conv-alpha-prep",
        title="Alpha Cutover & Beacon Prep",
        expires_at=datetime(2026, 4, 15, 0, 0, tzinfo=IST),
        messages=[
            {
                "id": "seed-msg-1",
                "role": "user",
                "content": "Remind me what we decided for the Orion warehouse cutover cap.",
            },
            {
                "id": "seed-msg-2",
                "role": "assistant",
                "content": "The Orion warehouse vendor cap is INR 45,000 ahead of the March 5 IST sign-off.",
            },
        ],
    )
    await repo.create_workflow(
        workflow_id="seed-wf-morning-brief",
        name="Lumora Morning Briefing",
        description="Summarize open Alpha/Beacon tasks and IST calendar events.",
        definition={"steps": ["fetch_events", "fetch_tasks", "summarize"]},
    )
    await repo.create_memory_fact(
        fact_id="seed-mem-timezone",
        subject="Meera Iyer",
        fact_text="Primary working timezone is Asia/Kolkata (IST) at Lumora Systems.",
        source="profile/settings-profiles.json",
    )

    await repo.link_entities("note", note_alpha["id"], "task", task_cutover["id"], link_kind="tracks")
    await repo.link_entities("note", note_beacon["id"], "event", event_handover["id"], link_kind="prepares")

    return {"notes": 3, "tasks": 2, "events": 1, "conversations": 1, "messages": 2}
