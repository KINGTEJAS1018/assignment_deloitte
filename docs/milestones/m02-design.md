# Milestone 2 — Design Note: SQLite Data Layer

## Architecture Decisions
1. **SQLite Engine & Pragmas (`src/assistant/data/database.py`):**
   - Configured SQLAlchemy 2.0 on local SQLite (`settings.db_path`) with `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL`, and `PRAGMA busy_timeout = 5000` on every connection for crash durability and safe concurrent readers/writers.
2. **Schema & Reversible Migrations (`orm.py`, `migrations.py`):**
   - Models all 6 assistant entities (`notes`, `tasks`, `events`, `conversations`/`messages`, `workflows`, `memory_facts`) plus `entity_links`, `record_history`, `schema_migrations`, and `search_fts` (FTS5).
   - `upgrade_to()` and `downgrade_to()` track applied versions in `schema_migrations`, including `0003_add_note_summary_with_data_backfill` which converts existing note rows during schema evolution and cleanly drops `summary` on downgrade.
3. **Link Deletion Rules:**
   - `conversations -> messages` uses `ON DELETE CASCADE` (messages are owned by their conversation).
   - Peer `entity_links` (e.g., `note <-> task`, `note <-> event`) unlink on deletion without deleting the linked partner record.
4. **Unified Full-Text Search (`search_fts`):**
   - Uses SQLite `FTS5` (`tokenize='unicode61'`) indexing `notes`, `tasks`, and `messages` in one query (`AssistantStore.search`), kept synchronized on create, update, soft-delete, restore, and purge.
5. **Change History & Git-Style Concurrent Merge:**
   - Every mutation writes an immutable snapshot to `record_history`, enabling full audit trails and `restore_note_version()`.
   - Stale `expected_version` updates run a 3-way merge against the `record_history` base snapshot: non-conflicting fields auto-merge, list fields (`tags`) union-merge, and overlapping text edits preserve both versions with `<<<<<<<` / `=======` / `>>>>>>>` markers (or raise `MergeConflictError` when `on_conflict="raise"`).
6. **Soft Delete & Plain-English Retention (`RetentionPolicy`):**
   - Soft-deleted records hide from active queries and FTS5, can be restored (`restore_note`), appear in `preview_expiring(within_days=...)`, and are permanently removed by `purge_expired()` after their grace period or explicit `expires_at`.

## Deviations / Notes
- Implemented an explicit SQLite migration runner (`migrations.py`) instead of Alembic to keep M2 zero-config, single-file-DB friendly, and cleanly reversible with `FTS5` virtual tables.
