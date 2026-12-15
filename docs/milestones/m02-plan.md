# Milestone 2 — Before You Code Plan: Data Layer

## 1. Objective
Build a local-first SQLite persistence layer (`src/assistant/data/`) behind clean repositories so the rest of the assistant can store, query, version, link, merge, search, and expire **notes, tasks, calendar events, conversations/messages, workflows, and memory facts** without knowing SQL or storage details.

## 2. Risks Identified
1. **Concurrent writer overwrites:** Two callers (e.g., a user edit and a background sync) updating the same record concurrently could silently clobber each other's work.
2. **Schema evolution losing data:** Altering SQLite tables without versioned, reversible migrations or data backfills could crash on existing databases.
3. **Orphaned links & stale FTS index:** Deleting or soft-deleting a note/task/conversation without updating links or SQLite FTS5 leaves broken references or phantom search hits.
4. **Windows SQLite file locking:** Open SQLAlchemy connection pools in tests can lock temp DB files on Windows unless connections use `WAL` + `busy_timeout` and explicit `dispose()`.
5. **Accidental deletion via TTL:** Unclear retention rules could silently delete active user notes or events.

## 3. Assumptions
- **SQLite only** (with built-in `FTS5` and `unicode61` tokenizer for UTF-8 / mixed Hindi-English search).
- **Explicit link semantics:**
  - `Conversation -> Message`: parent-child ownership (`CASCADE` on delete; soft-delete/restore cascades to messages).
  - `entity_links` (e.g., Note ↔ Task, Event ↔ Note): peer association; deleting one side **unlinks** the edge without deleting the linked partner.
- **Deterministic git-like merge contract:** Concurrent edits trigger a 3-way merge from the caller's `expected_version` snapshot. Non-conflicting fields auto-merge; conflicting text fields preserve **both** edits with explicit `<<<<<<<` / `=======` / `>>>>>>>` markers so nothing is silently lost.
- **Plain-English TTL rules:** Notes, events, workflows, and memory never expire automatically unless given an explicit `expires_at`; soft-deleted items have a configurable grace period (default 30 days) before permanent purge; users can preview upcoming expirations first.

## 4. Brief Ambiguities & Gaps (see `docs/gap-log.md`)
- **Multi-dataset full-text search:** Not specified -> Unified `search_fts` SQLite FTS5 virtual table indexing `notes`, `tasks`, and `messages` in one query.
- **Merge conflict strategy:** Left to us -> Optimistic `version` check + 3-way merge using `record_history` base snapshot + git-style conflict markers for overlapping text edits.
- **Retention/TTL scope:** Left to us -> Configurable `RetentionPolicy` with `preview_expiring()` and `purge_expired()`, defaulting to safe opt-in expiration.

## 5. Definition of Done
- Reversible forward/backward SQLite migrations (`upgrade` / `downgrade`), including a data-converting migration (`0003_add_note_summary`).
- Repository layer hides all SQL/ORM details and logs operations through M1 `ObservabilitySystem`.
- FTS5 search returns ranked results across notes, tasks, and messages (including UTF-8 mixed-script text).
- Change history records every mutation and restores any prior version cleanly.
- Concurrent edit merge preserves both edits deterministically without data loss.
- Soft-delete + restore + TTL preview + safe purge all work and are verified by offline `pytest` tests using synthetic seed data (`seed_data_info.pdf` world) without touching real user data.
