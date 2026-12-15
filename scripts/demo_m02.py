"""Repeatable offline Milestone 2 demonstration script."""

from __future__ import annotations

import tempfile
from pathlib import Path

from assistant.core.config import load_settings
from assistant.core.logging import configure_logging
from assistant.core.observability import ObservabilitySystem
from assistant.data import AssistantStore, DatabaseManager, downgrade_to, get_current_schema_version, upgrade_to
from assistant.data.seed import load_lumora_seed_data


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp) / "m02_demo_data"
        settings = load_settings(env_file=None, environ={"ASSISTANT_DATA_DIR": str(data_dir)})
        logger, scrubber = configure_logging(settings)
        obs = ObservabilitySystem(settings.observability_dir, scrubber=scrubber)

        db = DatabaseManager(settings.resolved_data_dir / settings.db_filename)
        try:
            print("1. Running reversible migrations...")
            v = upgrade_to(db)
            print(f"   Upgraded schema version: v{v}")
            v_down = downgrade_to(db, 2)
            print(f"   Downgraded to v{v_down}, re-upgrading to v{upgrade_to(db)}...")

            store = AssistantStore(db, observability=obs)
            print("2. Loading Lumora Systems synthetic seed data...")
            counts = load_lumora_seed_data(store)
            print(f"   Seeded: {counts}")

            print("3. Full-text search across notes, tasks, and messages for 'Orion'...")
            hits = store.search("Orion")
            for hit in hits:
                print(f"   [{hit.entity_type}] {hit.title}: {hit.snippet}")

            print("4. Demonstrating concurrent 3-way git-style merge...")
            r1 = store.update_note(
                "seed-note-alpha-charter",
                expected_version=1,
                content="Writer A: Updated Orion checklist at 10:00 IST.",
                changed_by="writer_a",
            )
            r2 = store.update_note(
                "seed-note-alpha-charter",
                expected_version=1,  # Stale version! Triggers 3-way merge
                content="Writer B: Added backup carrier contact.",
                tags=["merged-tag"],
                changed_by="writer_b",
            )
            print(f"   Conflict detected: {r2.had_conflict}, fields: {r2.conflicted_fields}")
            print(f"   Merged tags: {r2.record.tags}")
            print(f"   History versions recorded: {len(store.get_history('note', 'seed-note-alpha-charter'))}")

            print("5. Retention policy & upcoming expirations...")
            for line in store.retention.describe():
                print(f"   - {line}")
            upcoming = store.preview_expiring(within_days=60, as_of=r1.record.updated_at)
            print(f"   Upcoming expiring records (next 60d): {len(upcoming)}")
            print(f"   Schema version active: v{get_current_schema_version(db)}")
        finally:
            db.dispose()
            for handler in list(logger.handlers):
                handler.close()
                logger.removeHandler(handler)


if __name__ == "__main__":
    main()
