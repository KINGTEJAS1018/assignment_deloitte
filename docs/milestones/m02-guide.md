# Milestone 2 — Step-by-Step Build Guide (Portable for Any Machine)

Follow these steps in order to build Milestone 2 on a fresh machine (assuming Milestone 1 is already set up in `.venv`).

## Prerequisites
1. Activate your Milestone 1 virtual environment:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```
2. Ensure `sqlalchemy==2.0.49` is listed in `pyproject.toml` under `dependencies` and installed:
   ```powershell
   pip install --no-build-isolation -e ".[dev]"
   ```
3. Verify your Python `sqlite3` build supports `FTS5`:
   ```powershell
   python -c "import sqlite3; c=sqlite3.connect(':memory:'); c.execute('CREATE VIRTUAL TABLE t USING fts5(b)'); print('FTS5 OK')"
   ```

---

## Step 1: Write the Milestone 2 Plan & Update the Gap Log
1. Create `docs/milestones/m02-plan.md` documenting:
   - Risks (concurrent overwrites, schema changes losing data, orphaned links/stale FTS, Windows file locks, accidental TTL purge).
   - Link rules (`Conversation -> Message` CASCADE vs `entity_links` peer unlink).
   - Git-like 3-way merge contract and plain-English TTL rules.
2. Append `GAP-10` (FTS5 unified index), `GAP-11` (3-way merge contract), and `GAP-12` (link & TTL rules) to `docs/gap-log.md`.

---

## Step 2: Extend Domain Models & Errors (`src/assistant/core/`)
1. In `src/assistant/core/models.py`:
   - Add `version: int = 1`, `deleted_at: datetime | None = None`, and `expires_at: datetime | None = None` to `DomainModel`.
   - Add `WorkflowDefinition` and `MemoryFact` models so all 6 M2 entity types exist in `core/models.py`.
2. In `src/assistant/core/errors.py`:
   - Add `RecordNotFoundError` and `MergeConflictError`.

---

## Step 3: Build the SQLite Engine & ORM Schema (`src/assistant/data/`)
1. Create `src/assistant/data/database.py`:
   - Implement `DatabaseManager(db_path)` wrapping SQLAlchemy `create_engine` + `sessionmaker`.
   - Attach a `connect` event listener running:
     - `PRAGMA foreign_keys = ON`
     - `PRAGMA journal_mode = WAL`
     - `PRAGMA busy_timeout = 5000`
   - Expose `session()` context manager (commit/rollback/close) and `dispose()` (critical on Windows).
2. Create `src/assistant/data/orm.py`:
   - Define `Base(DeclarativeBase)` and ORM tables:
     - `NoteRow` (`notes`), `TaskRow` (`tasks`), `EventRow` (`events`)
     - `ConversationRow` (`conversations`) + `MessageRow` (`messages` with `ForeignKey("conversations.id", ondelete="CASCADE")`)
     - `WorkflowRow` (`workflows`), `MemoryFactRow` (`memory_facts`)
     - `EntityLinkRow` (`entity_links`) for peer links
     - `RecordHistoryRow` (`record_history`) for immutable version snapshots

---

## Step 4: Implement Reversible Migrations (`src/assistant/data/migrations.py`)
1. Track applied versions in `schema_migrations(version, name, applied_at)`.
2. Implement `upgrade_to(db, target_version=None)` and `downgrade_to(db, target_version)`:
   - **v1 (`0001_initial_schema`):** Create all 9 relational tables + `search_fts` (`USING fts5(..., tokenize='unicode61')`). Downgrade drops them.
   - **v2 (`0002_add_retention_and_soft_delete_indexes`):** Add indexes on `deleted_at`, `expires_at`, `entity_links`, and `record_history`. Downgrade drops them.
   - **v3 (`0003_add_note_summary_with_data_backfill`):** Add `notes.summary`, backfill existing rows from the first line of `content`, and drop `summary` on downgrade.

---

## Step 5: Implement Repositories, FTS5, History, Merge & TTL (`src/assistant/data/repositories.py`)
1. Create `AssistantStore(db, observability=..., retention=...)`:
   - Run `upgrade_to(db)` on startup when `auto_migrate=True`.
   - Implement CRUD methods for `notes`, `tasks`, `events`, `conversations`/`messages`, `workflows`, and `memory_facts`.
   - On every create/update/soft_delete/restore:
     - Write a JSON snapshot into `record_history`.
     - Sync `search_fts` for `note`, `task`, and `message` (delete from `search_fts` on soft-delete/purge).
2. Implement **3-way git-style merge** (`_three_way_merge`):
   - Compare `base` (from `record_history` at `expected_version`), `current`, and `incoming`.
   - Auto-merge non-conflicting fields, union-merge list fields (`tags`), and wrap overlapping text edits in `<<<<<<<` / `=======` / `>>>>>>>` conflict markers (or raise `MergeConflictError` if `on_conflict="raise"`).
3. Implement **TTL / Retention** (`RetentionPolicy`, `preview_expiring`, `purge_expired`):
   - `preview_expiring(within_days=7)` lists upcoming `expires_at` and soft-deleted grace-period expirations.
   - `purge_expired()` removes expired rows, cleans up `search_fts` and `entity_links`, and cascades `conversations -> messages`.

---

## Step 6: Add Synthetic Seed Data, Tests & Verification
1. Create `src/assistant/data/seed.py` with idempotent synthetic data (`Meera Iyer`, `Lumora Systems`, `Asia/Kolkata`, March 2026, Projects `Alpha` & `Beacon`).
2. Create `tests/m02/test_m02_data_layer.py` testing migrations (upgrade/downgrade + backfill), all 6 entity CRUDs, CASCADE vs peer unlink, FTS5 search (including UTF-8), 3-way merge + version restore, and soft-delete/TTL preview & purge.
3. Run offline verification:
   ```powershell
   pytest -v
   python scripts/demo_m02.py
   ```
4. Document architecture & deviations in `docs/milestones/m02-design.md`.
