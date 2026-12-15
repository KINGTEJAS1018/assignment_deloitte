# M2 — Data Layer Plan (Updated for Implementation)

## Goal
Provide durable, async SQLite storage (`src/assistant/db/`) for **notes, tasks, events, conversations/messages, workflows, and memory facts** with **Alembic** migrations, clean repositories, unified FTS5 search, change history & restore, git-style conflict merging, and explicit TTL retention rules.

## Architecture & Decisions
1. **Engine & Sessions (`db/engine.py`, `db/session.py`):**
   - Async SQLAlchemy 2.x + `aiosqlite` with `PRAGMA foreign_keys=ON`, `PRAGMA journal_mode=WAL`, and `PRAGMA busy_timeout=5000`.
2. **Alembic Migrations (`alembic/`, `db/migrations.py`):**
   - Alembic owns schema revisions (`0001_initial_schema` with `search_fts` FTS5, `0002_note_summary_backfill` demonstrating schema change + existing row conversion, `0003_m03_service_tables`).
   - Reversible `upgrade` / `downgrade` works both from CLI (`alembic upgrade head`, `alembic downgrade -1`) and programmatically on temporary test databases.
3. **ORM Models & Link Rules (`db/models.py`):**
   - `conversations -> messages`: parent-child ownership with `ON DELETE CASCADE`.
   - `entity_links`: peer relationships (e.g., `note <-> task`, `note <-> event`); deleting one entity unlinks edges without deleting the linked partner.
   - `record_history`: immutable JSON snapshots on every create/update/merge/soft-delete/restore.
4. **Full-Text Search (`search_fts`):**
   - SQLite `FTS5` (`tokenize='unicode61'`) indexing `notes`, `tasks`, and `messages` in one query, updated automatically by repositories and cleared on soft-delete/purge.
5. **Concurrent Writer Strategy (Optimistic Version + Git-Style Merge):**
   - Every mutable record carries an integer `version` column.
   - Callers pass `expected_version`. If stale (`expected_version != current.version`), a 3-way merge runs using the `record_history` snapshot at `expected_version`:
     - Non-conflicting fields auto-merge cleanly.
     - List fields (`tags`) union-merge without data loss.
     - Overlapping text conflicts either preserve both edits with `<<<<<<<` / `=======` / `>>>>>>>` markers (`on_conflict="auto_merge"`) or raise `MergeConflictError` (`on_conflict="raise"`).
6. **Soft Deletion & Plain-English TTL Retention (`RetentionPolicy`):**
   - Soft deletion sets `deleted_at` and hides records from default queries/FTS5 while allowing `restore`.
   - `RetentionPolicy` defaults to safe opt-in `expires_at` plus a 30-day grace period for soft-deleted items, with `preview_expiring()` and `purge_expired()`.
7. **Synthetic Seed Data (`db/seed.py`):**
   - Idempotent Lumora Systems sample dataset (`Meera Iyer`, `Asia/Kolkata`, March 2026, Projects `Alpha` & `Beacon`) strictly for offline tests and evaluator demos.

## Definition of Done
- Alembic upgrades from empty DB to `head` and downgrades cleanly (including data-converting `0002`).
- Isolated async `pytest` tests (`tmp_path`) verify CRUD across all 6 entities, link deletion rules, FTS5 search, history restore, 3-way merge conflicts, and TTL preview/purge without touching real user data.
