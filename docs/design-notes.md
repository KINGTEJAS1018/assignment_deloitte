# M1–M3 Architecture & Design Notes

## Milestone 1: Foundation (`config.py`, `logging_setup.py`, `observability.py`)
- Flat TOML / environment (`ASSISTANT_*`) / explicit overrides precedence with strict unknown-key rejection.
- `SettingsManager.reload()` applies runtime-safe fields (`log_level`, `observability_enabled`, `rate_limit_per_minute`, `max_request_bytes`) atomically and raises `RestartRequiredError` on `data_dir`, `api_token`, `allowed_workspaces`, etc.
- Protected OS folder validation rejects roots (`/`, `C:\`) and OS directories (`C:\Windows`, `Program Files`, `/etc`, etc.).
- Structured JSON logging redacts credentials/tokens and records both ISO-8601 UTC and UNIX epoch timestamps; `RunTracker` logs runs to `<data_dir>/runs/runs.jsonl` and accepts `run_id` correlation from HTTP requests.

## Milestone 2: Data Layer (`src/assistant/db/`, `alembic/`)
- Async SQLAlchemy 2.x + `aiosqlite` with `PRAGMA foreign_keys=ON`, `journal_mode=WAL`, and `busy_timeout=5000`.
- **Alembic** manages schema revisions (`0001_initial_schema`, `0002_note_summary_backfill`, `0003_m03_tables`) with `render_as_batch=True` for SQLite downgrade support.
- `AssistantRepository` hides SQL/ORM details across all 6 entities (`notes`, `tasks`, `events`, `conversations`/`messages`, `workflows`, `memory_facts`), keeps `search_fts` (SQLite FTS5 `unicode61`) synchronized, cascades `conversations -> messages` while unlinking peer `entity_links`, records `record_history`, resolves concurrent edits via 3-way git-style merge (or raises `ConflictError` in strict mode), and exposes `RetentionPolicy` (`describe`, `preview_expiring`, `purge_expired`).

## Milestone 3: Service Layer & Local API (`src/assistant/services/`, `src/assistant/api/`, `main.py`)
- Transport-agnostic `WorkspaceBoundary` + `FileService`, `EventHookBus`, `TaskService`, `NoteService`, and `CalendarService` (DST-safe `ZoneInfo` recurrence expansion, `exdates`, `overrides`, `find_clashes`).
- FastAPI `/api/v1/*` routes enforce `HTTPBearer` token auth (enabling Swagger UI **Authorize 🔒**), SQLite-persisted `Idempotency-Key`, sliding-window rate limits (`429`), request size limits (`413`), scrubbed error responses, and `X-Request-ID` → `RunTracker` correlation.
- Root `main.py` runs `uvicorn main:app --reload`, auto-runs Alembic `upgrade head`, and seeds synthetic Lumora Systems sample data when empty for immediate manual evaluation.

## Milestone 4: Concurrent Work, Streaming & Background Jobs (`src/assistant/jobs/`)
- **Concurrency & Persistence (`queue.py`):** SQLite-backed `background_jobs` and `scheduled_jobs` (Alembic `0004`) survive restarts (`recover_interrupted()`), run in priority order capped by `asyncio.Semaphore(max_concurrent_jobs)`, retry failures with exponential backoff, move exhausted jobs to `dead_letter`, and log every attempt through M1 `RunTracker`.
- **Schedules & Missed-Job Policies (`SchedulerService`):** Supports one-off and recurring reminders / daily briefings in IANA `ZoneInfo` across DST transitions with `run_late`, `drop`, and `merge` catch-up policies.
- **Streaming & Live Progress Feed (`feed.py`, `api/app.py`):** SSE (`/api/v1/stream/text`, `/api/v1/feed`) and WebSocket (`/api/v1/ws/stream`) support bit-by-bit streaming with mid-stream client cancellation plus a single live progress feed across jobs, uploads, and streams.
- **Resumable Safety-Checked Uploads (`uploads.py`):** Chunked uploads (`init`, `chunk`, `finalize`, `cancel`) resume by byte offset, verify paths via M3 `WorkspaceBoundary`, reject spoofed executables/invalid PDF/UTF-8 payloads, and support cancellable long imports.
- **Invalidation-Safe Cache (`cache.py`):** `CacheService` stores TTL responses tagged with a SQLite mutation epoch (`notes`/`tasks`/`events` count + latest `updated_at`), ensuring `/api/v1/briefing` hits cache when unchanged and refreshes automatically after any write.
