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
