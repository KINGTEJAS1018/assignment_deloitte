# Local Desktop Assistant — Complete Architecture, Component & Milestone Reference

> **Purpose of this document:** A deep-dive engineering reference covering **what** each deliverable is, **why** architectural decisions were made, and **how** the M1–M3 foundation works internally, plus the M4–M10 blueprint. For concise implemented summaries of **Milestones 4 & 5**, see [design-notes.md](file:///D:/Projects/Assignment%20Deloitte/docs/design-notes.md).

---

## 1. Whole-System Overview & Ground Rules

Per the assignment brief (`file .pdf`), the system is a **local-first, privacy-preserving backend and agent layer** (no frontend UI required; optional frontends/clients connect over HTTP/WebSocket).

### Core Architectural Constraints (Non-Negotiable Across All 10 Milestones)
1. **Local First:** All data, logs, run traces, vector indexes, and user files live strictly under user-configured local paths.
2. **Only LLM API Calls Leave the Machine:** Starting in M5, outbound network traffic is permitted **only** to configured LLM API providers. Zero telemetry, zero external SaaS databases, zero external observability services.
3. **SQLite Only:** All structured state, FTS5 search, idempotency cache, job queues (M4), and LangGraph checkpoints (M7) live in SQLite (no Postgres, Redis, Celery, or Kubernetes).
4. **Single Local API Token:** Designed for a single desktop owner authenticated via one local bearer token (`ASSISTANT_API_TOKEN`); no multi-tenant user accounts or RBAC.
5. **Secrets Stay Out of Git & Logs:** Real API keys, tokens, `.env`, `config.toml`, `/data/`, `/logs/`, and `*.db` files are excluded via `.gitignore` and scrubbed before logging.
6. **Offline Deterministic Tests:** Automated tests use `tmp_path` and never touch real personal data or require live LLM/network access unless a later milestone explicitly states otherwise.

### High-Level Layered Architecture & Request Lifecycle

```mermaid
flowchart TD
    Client["Client / Swagger UI (/docs)"] -->|"HTTP + Bearer Token + X-Request-ID + Idempotency-Key"| Middleware["Middleware: Size Guard (413) & Rate Limit (429)"]
    Middleware -->|"Wraps request"| RunTracker["M1 RunTracker (runs/runs.jsonl)"]
    Middleware --> Auth["HTTPBearer Auth (constant-time compare)"]
    Auth --> Idem["Idempotency Check (SQLite idempotency_records)"]
    Idem -->|"Tasks / Notes"| RecSvc["TaskService & NoteService"]
    Idem -->|"Events"| CalSvc["CalendarService (DST Recurrence & Clashes)"]
    Idem -->|"Files"| FileSvc["FileService + WorkspaceBoundary"]
    RecSvc --> Hooks["EventHookBus (hook_deliveries)"]
    CalSvc --> Hooks
    RecSvc --> Repo["M2 AssistantRepository (AsyncSession)"]
    CalSvc --> Repo
    Hooks --> Repo
    Repo --> DB["SQLite WAL DB (notes, tasks, events, history, FTS5)"]
    FileSvc -->|"Path.resolve().is_relative_to()"| WS["Allowed Workspace Folders"]
```

**Why this layering?**
- Business rules (e.g., task hooks, recurring calendar DST math, workspace path boundaries) live inside `src/assistant/services/`, **not** inside FastAPI routes. When M5–M9 LangGraph agents invoke assistant tools directly inside Python, they call the exact same service contracts as HTTP clients without duplicating validation or bypassing security boundaries.
- SQL queries, transactions, FTS5 indexing, and conflict merging live inside `AssistantRepository`, so services and API routes never know SQLite implementation details.

---

## 2. Milestone Deliverables: What, Why & How (M1–M3)

### Milestone 1 — Foundation and Python Core
| Deliverable | What It Is | Why Needed | How Implemented |
|---|---|---|---|
| Reproducible setup | `pyproject.toml`, `.env.example`, `config.example.toml`, `.gitignore`, `README.md` | Fresh machines must install cleanly without leaking `.env` or DBs into Git | Editable install via `pip install -e ".[dev]"`; `.gitignore` blocks `/data/`, `/logs/`, `.env`, `config.toml`, `*.db*` |
| Multi-source config & precedence | `Settings.from_sources()` | Desktop users configure via files, env vars, or per-run overrides | Explicit order: `defaults < TOML < ASSISTANT_* env < overrides`; unknown keys & env vars fail fast with `difflib` closest-match hints |
| Runtime-safe reload | `SettingsManager.reload()` | Tightening logging/rate limits shouldn't require restart, while moving `data_dir` or changing tokens mid-flight would corrupt state | Fields partitioned into `RUNTIME_MUTABLE` vs `RESTART_REQUIRED`; atomic swap under `RLock` |
| Protected local paths | `_validate_safe_directory()` | Stops accidental configuration of `C:\Windows`, `Program Files`, `/etc`, or drive roots | Resolves paths and rejects drive/filesystem roots plus known OS directories |
| Secret-safe structured logging | `configure_logging()` | Needs readable JSON logs for debugging without exposing tokens/passwords | `RotatingFileHandler` (`<data_dir>/logs/app.log`, 5 MB x 3) + `RedactionFilter` + `JSONFormatter` (ISO-8601 + UNIX timestamps) |
| Local observability | `RunTracker` | Every operation needs traceable `run_id`, timestamps, duration, status, and optional cost | Context manager `track()` writes JSON lines to `<data_dir>/runs/runs.jsonl` |

### Milestone 2 — Async SQLite Data Layer
| Deliverable | What It Is | Why Needed | How Implemented |
|---|---|---|---|
| Async SQLite storage | `create_database_engine()`, `create_session_factory()`, `models.py` | Stores tasks, notes, events, conversations/messages, workflows, and memory facts across restarts cleanly with FastAPI/M4 concurrency | `sqlite+aiosqlite` enabling `PRAGMA foreign_keys=ON`, `journal_mode=WAL`, `busy_timeout=5000` |
| Schema migrations | Alembic (`alembic/`, `migrations.py`) | Database structure must evolve safely and roll back when needed (including converting existing data) | Standard Alembic revisions (`0001`–`0003`) with `render_as_batch=True` for SQLite; `0002` backfills `notes.summary` |
| Storage abstraction | `AssistantRepository` | Prevents services/API/agents from coupling to SQL/ORM internals | Single async repository class exposing clean Python methods returning plain dicts / `MergeOutcome` |
| Linking & deletion semantics | `conversations -> messages` FK + `entity_links` | Deleting a conversation must delete its messages, whereas deleting a task linked to a note must not delete the note | `ON DELETE CASCADE` on `messages.conversation_id`; peer `entity_links` run `_unlink_all()` instead of cascading |
| Full-text search | `search_fts` virtual table | Search notes, tasks, and chat messages together quickly with UTF-8 / multilingual support | SQLite `FTS5` with `tokenize='unicode61'` and `bm25()` ranking, synced on every create/update/soft-delete/restore/purge |
| Change history & restore | `record_history` + `restore_note_version()` | Lets users recover prior versions after accidental edits | Every write appends an immutable JSON snapshot; restoring writes a new latest version preserving full audit history |
| Concurrent writer conflict rule | Optimistic `version` + `_three_way_merge()` | Prevents silent overwrites when two writers modify a record concurrently | Compares `incoming` against `base` snapshot at `expected_version`; non-overlapping fields auto-merge, lists union-merge, overlapping text produces git conflict markers (`<<<<<<<`/`=======`/`>>>>>>>`), or raises `ConflictError` when `on_conflict="raise"` |
| Soft delete & TTL retention | `deleted_at`, `expires_at`, `RetentionPolicy` | Safe recoverability and transparent expiration before permanent purge | Soft-deleted records hide from active queries/FTS; `RetentionPolicy.describe()` explains rules; `preview_expiring()` previews upcoming deletions; `purge_expired()` removes expired items safely |

### Milestone 3 — Service Layer & Local API
| Deliverable | What It Is | Why Needed | How Implemented |
|---|---|---|---|
| Isolated service layer | `TaskService`, `NoteService`, `CalendarService`, `FileService`, `EventHookBus` | Ensures HTTP API and future agents (M5+) enforce identical business rules | All domain rules and hook emissions live in `src/assistant/services/`; FastAPI delegates directly to them |
| Local HTTP API & Swagger UI | `FastAPI` (`/api/v1/*`) + `main.py` | Lets tools, future UIs, and evaluators inspect and invoke capabilities locally | Versioned `/api/v1` endpoints, auto-generated `/docs` OpenAPI UI, served via `uvicorn main:app --reload` |
| Single-token access control | `HTTPBearer` (`_require_auth`) + `127.0.0.1` binding | Protects local data from unauthorized callers on shared Wi-Fi while fitting single-user desktop UX | Constant-time `secrets.compare_digest` check; enables Swagger UI **Authorize 🔒** modal |
| User-defined file boundary | `WorkspaceBoundary` | Assistant must never touch files outside user-approved directories | Default `allowed_workspaces = ()` denies all file ops; `resolve_safe_path()` resolves symlinks and enforces `is_relative_to()` |
| Idempotent retries | `_idempotent()` + `idempotency_records` | Network/client restarts retrying `POST`/`PATCH` must not duplicate data | Persists SHA-256 request hash & response in SQLite keyed by `Idempotency-Key`; returns cached response on match or `409` on mismatch |
| Recurring events & DST | `CalendarService.list_occurrences()` | Weekly/daily/monthly series must handle single-week exceptions and Daylight Saving Time without shifting local hour | Expands dates and combines with local wall-clock time via `ZoneInfo(timezone)`, skipping `exdates`, applying `overrides`, and flagging overlaps (`find_clashes`) |
| Rate & size limits | `_RateLimiter` + body byte check | Protects local process from runaway scripts (`429`) and oversized payloads (`413`) | Sliding 60-second timestamp `deque` (`rate_limit_per_minute`) + `max_request_bytes` check in middleware |
| Event hooks & request correlation | `EventHookBus` + `X-Request-ID` middleware | Allows local scripts to react to task/event changes and correlates HTTP calls with M1 traces | Hooks record status in `hook_deliveries`; `X-Request-ID` passes into `RunTracker.track(run_id=...)` |

---

## 3. File-by-File & Function-by-Function Reference (Current Codebase)

### 3.1 Root & Configuration Files

#### `main.py`
*Entrypoint for `uvicorn main:app --reload`.*
- `_read_dotenv(path: Path) -> dict[str, str]`: Lightweight parser reading `.env` key/value pairs without extra dependencies (process environment variables take precedence).
- `create_default_app() -> FastAPI`: Wires the entire M1–M3 stack: resolves `ASSISTANT_DATA_DIR` (defaults to `./data`), ensures `./data/workspace` exists as default `ASSISTANT_ALLOWED_WORKSPACES`, loads `Settings` & `SettingsManager`, configures `logging_setup` & `RunTracker`, runs `upgrade_db(db_path)` (Alembic), creates async engine & `AssistantRepository`, attaches `EventHookBus` local logger, seeds Lumora sample data via async `lifespan` on startup, and disposes engine cleanly on shutdown.
- `app`: Module-level `FastAPI` instance imported by Uvicorn.

#### `pyproject.toml`, `alembic.ini`, `.env.example`, `config.example.toml`, `.gitignore`
- `pyproject.toml`: Declares Python `>=3.12`, pinned runtime dependencies (`SQLAlchemy`, `aiosqlite`, `alembic`, `fastapi`, `pydantic`, `uvicorn`), `dev` dependencies (`httpx`, `pytest`, `pytest-cov`, `pytest-asyncio`), and `pytest` config (`pythonpath = ["src"]`).
- `alembic.ini`: Points Alembic to `alembic/` with `path_separator = os` and fallback `sqlite:///./data/assistant.db`.
- `.env.example` & `config.example.toml`: Safe committed templates documenting supported variables and TOML format.
- `.gitignore`: Excludes `.venv/`, `.env`, `config.toml`, `/data/`, `/logs/`, `*.db*`, and caches.

---

### 3.2 Milestone 1 Modules (`src/assistant/`)

#### `src/assistant/config.py`
- `ConfigurationError(ValueError)`: Raised for missing TOML, unknown settings/env vars, invalid values, or protected directories.
- `RestartRequiredError(ConfigurationError)`: Raised when `SettingsManager.reload()` detects changes to restart-required fields.
- `_validate_safe_directory(raw_path, field_name) -> Path`: Rejects POSIX system prefixes (`/`, `/etc`, `/usr`, `/bin`, `/sbin`, `/system`, `/library`, `/var`), drive roots (`len(parts) <= 1`), and Windows system folders (`Windows`, `Program Files`, `Program Files (x86)`, `ProgramData`, `System Volume Information`, `$Recycle.Bin`).
- `_parse_bool(value, field_name) -> bool`: Accepts booleans or string literals (`true/1/yes/on`, `false/0/no/off`).
- `_parse_int(value, field_name, *, minimum, maximum) -> int`: Validates bounded integers.
- `Settings` *(frozen dataclass)*:
  - Fields: `app_name`, `environment`, `data_dir`, `log_level`, `observability_enabled`, `api_host`, `api_port`, `api_token`, `allowed_workspaces`, `rate_limit_per_minute`, `max_request_bytes`.
  - `from_sources(*, config_file=None, environ=None, overrides=None) -> Settings`: Merges defaults → TOML → `ASSISTANT_*` env vars (raising `ConfigurationError` with `difflib` hints on unknown `ASSISTANT_*` keys) → explicit overrides, then calls `_validated()`.
  - `_validated(values) -> Settings`: Rejects unknown keys (with `difflib` hints) and validates every field.
- `SettingsManager`:
  - `RUNTIME_MUTABLE`: `log_level`, `observability_enabled`, `rate_limit_per_minute`, `max_request_bytes`.
  - `RESTART_REQUIRED`: `app_name`, `environment`, `data_dir`, `api_host`, `api_port`, `api_token`, `allowed_workspaces`.
  - `current` *(property)* & `reload() -> Settings`: Thread-safe (`RLock`) reload rejecting any `RESTART_REQUIRED` delta without mutating active settings.

#### `src/assistant/logging_setup.py`
- `redact_sensitive_data(message: str) -> str`: Masks `password/passwd/secret/token/api_key/authorization` key-value pairs (`=[REDACTED]`) and `Bearer <token>` strings (`Bearer [REDACTED]`).
- `RedactionFilter(logging.Filter)`: Scrubs `record.getMessage()` before formatting.
- `JSONFormatter(logging.Formatter)`: Formats each log record as single-line JSON with `timestamp` (UTC ISO-8601), `timestamp_unix` (float), `level`, `logger`, `message`, optional `run_id`, and redacted `exception` tracebacks.
- `configure_logging(settings: Settings) -> logging.Logger`: Clears existing handlers on `"assistant"`, creates `<data_dir>/logs/app.log` via `RotatingFileHandler` (`5 MB`, `backupCount=3`, UTF-8), attaches `JSONFormatter` and `RedactionFilter`.

#### `src/assistant/observability.py`
- `_utc_now() -> datetime`: Returns UTC timezone-aware `datetime`.
- `Run` *(dataclass)*: Holds `run_id`, `started_at`, `started_at_unix`, `status` (`running`/`completed`/`failed`), `duration_seconds`, `cost`.
- `RunTracker`:
  - `__init__(settings)`: Sets `enabled` and ensures `<data_dir>/runs/runs.jsonl` parent exists.
  - `_save(run)`: Appends JSON record (`run_id`, `started_at`, `started_at_unix`, `finished_at`, `finished_at_unix`, `status`, `duration_seconds`, `cost`) when `enabled=True`.
  - `list_runs(*, limit=20) -> list[dict]`: Reads most recent runs in reverse chronological order.
  - `track(cost=None, *, run_id=None)`: Context manager capturing monotonic `duration_seconds`, marking `completed` or `failed` (re-raising exceptions), and saving on exit.

#### `src/assistant/errors.py`
- `AssistantError`: Base exception carrying `code`, `status_code`, `message`, `details`.
- Subclasses: `NotFoundError` (`404`), `ConflictError` (`409`), `AccessDeniedError` (`403`), `RateLimitError` (`429`).

---

### 3.3 Milestone 2 Modules (`src/assistant/db/` & `alembic/`)

#### `src/assistant/db/base.py`, `engine.py`, `session.py`
- `Base(DeclarativeBase)`: Shared SQLAlchemy metadata for ORM models and Alembic `target_metadata`.
- `sqlite_url(database: Path | str) -> str`: Converts filesystem paths into `sqlite+aiosqlite:///...` URLs while preserving explicit `sqlite+...` URLs.
- `create_database_engine(database, *, echo=False, connect_args=None) -> AsyncEngine`: Builds async engine and attaches a `connect` hook setting `PRAGMA foreign_keys=ON`, `PRAGMA journal_mode=WAL`, and `PRAGMA busy_timeout=5000`.
- `create_session_factory(engine) -> async_sessionmaker[AsyncSession]`: Configures `expire_on_commit=False` so sessions stay explicit and caller-owned.

#### `src/assistant/db/models.py`
- `utc_now() -> datetime`: Default timestamp factory.
- Relational ORM tables:
  - `NoteRow` (`notes`), `TaskRow` (`tasks`), `EventRow` (`events` including M3 `recurrence_json`, `exdates_json`, `overrides_json`).
  - `ConversationRow` (`conversations`) + `MessageRow` (`messages` with `ForeignKey("conversations.id", ondelete="CASCADE")` and `cascade="all, delete-orphan"`).
  - `WorkflowRow` (`workflows`), `MemoryFactRow` (`memory_facts`).
  - `EntityLinkRow` (`entity_links` indexed on source and target).
  - `RecordHistoryRow` (`record_history` indexed on `(entity_type, entity_id, version)`).
  - `IdempotencyRecordRow` (`idempotency_records`) & `HookDeliveryRow` (`hook_deliveries`).

#### `alembic/env.py` & `alembic/versions/` & `src/assistant/db/migrations.py`
- `alembic/env.py`: Supports both offline/online CLI runs and injected connections (`config.attributes["connection"]`) with `render_as_batch=True` for SQLite column drops.
- Revisions:
  - `0001_initial_schema.py`: Creates all 9 base M2 tables, lookup indexes, and `search_fts` virtual table (`USING fts5(..., tokenize='unicode61')`). Downgrade drops all tables cleanly.
  - `0002_note_summary_backfill.py`: Adds `notes.summary` and backfills existing notes from the first line (max 120 chars) of `content`. Downgrade drops `summary` via `batch_alter_table`.
  - `0003_m03_tables.py`: Adds recurrence columns to `events` and creates `idempotency_records` and `hook_deliveries`. Downgrade reverses both.
- `src/assistant/db/migrations.py`:
  - `_make_config(db_path)`, `upgrade_db(db_path, revision="head")`, `downgrade_db(db_path, revision)`, `current_revision(db_path)`: Sync SQLAlchemy wrappers around Alembic commands so tests and startup scripts work against any SQLite path cleanly.

#### `src/assistant/db/repositories.py`
- Helpers: `_new_id()`, `_utc(dt)`, `_iso(dt)`.
- `RetentionPolicy` *(frozen dataclass)*: `soft_deleted_ttl_days=30`, optional per-type TTL days, `describe() -> list[str]` returning human-readable policy explanations.
- `MergeOutcome` *(dataclass)*: `record`, `had_conflict`, `conflicted_fields`.
- `_three_way_merge(...)`: Compares `base`, `current`, and `incoming` per field; auto-merges one-sided edits, union-merges `list_fields`, and wraps overlapping `text_fields` in conflict markers.
- `AssistantRepository`:
  - Internal helpers: `_add_history`, `_base_snapshot`, `_sync_fts`, `_delete_fts`, `_unlink_all`.
  - Notes: `create_note`, `get_note`, `list_notes`, `update_note` (3-way merge/conflict), `soft_delete_note`, `restore_note`, `restore_note_version`.
  - Tasks: `create_task`, `get_task`, `list_tasks`, `update_task`, `soft_delete_task`, `hard_delete_task` (unlinks edges + cleans FTS).
  - Events: `create_event`, `get_event`, `list_events`, `update_event`.
  - Conversations/Workflows/Memory: `create_conversation`, `get_conversation`, `hard_delete_conversation` (cascades messages + FTS + unlinks), `create_workflow`, `list_workflows`, `create_memory_fact`, `list_memory_facts`.
  - Links, History & Search: `link_entities`, `get_links`, `get_history`, `search(query, *, entity_types=None, limit=20)`.
  - Retention: `preview_expiring(*, within_days=7, as_of=None)`, `purge_expired(*, as_of=None)`.
  - M3 storage helpers: `get_idempotency`, `save_idempotency`, `record_hook_delivery`, `list_hook_deliveries`.

#### `src/assistant/db/seed.py`
- `load_lumora_seed_data(repo) -> dict[str, int]`: Idempotently seeds synthetic **Lumora Systems** data (`seed_data_info.pdf`: **Meera Iyer**, Bengaluru, `Asia/Kolkata`, March 2026): 3 notes (including mixed Hindi-English text & `-copy` draft), 2 tasks, 1 midnight-spanning IST event (`seed-event-beacon-handover`), 1 conversation with 2 messages, 1 workflow, 1 memory fact, and 2 peer links.

---

### 3.4 Milestone 3 Modules (`src/assistant/services/` & `src/assistant/api/`)

#### `src/assistant/services/files.py`
- `WorkspaceBoundary`: Normalizes `allowed_roots`; `resolve_safe_path(target_path)` denies if empty, resolves symlinks, and raises `AccessDeniedError` (`403`) unless inside an allowed root.
- `FileService`: `list_files(directory=".")` (filters symlinks escaping boundary), `read_text(path)`, `write_text(path, content)`, `delete_file(path)`.

#### `src/assistant/services/hooks.py`
- `EventHookBus`: `register(name, callback)`, `async emit(event_type, payload)` (isolates callback failures and records every attempt in `hook_deliveries`), `async list_deliveries(*, limit=50)`.

#### `src/assistant/services/records.py`
- `TaskService`: Transport-agnostic `create`, `get`, `list`, `update`, `delete` delegating to `AssistantRepository` and emitting `task.created`, `task.updated`, `task.completed`, and `task.deleted` hooks.
- `NoteService`: Transport-agnostic `create`, `get`, `list`, `update`, `delete`, `restore`, `history`, `restore_version`, `search`.

#### `src/assistant/services/calendar.py`
- Helpers `_tz(name)`, `_aware(dt, tz_name)`, `_advance_date(d, freq, interval)` (supports `daily`, `weekly`, `monthly` clamping end-of-month).
- `CalendarService`:
  - `create(...)`: Validates IANA timezone and chronological order (`end_at >= start_at`), detects clashes via `find_clashes()`, persists via `repo`, emits `event.created`.
  - `get(event_id)` & `update(...)`: Updates via `repo` (with 3-way merge / conflict check), computes clashes, emits `event.updated`.
  - `list_occurrences(*, range_start=None, range_end=None)`: Expands recurring events in local `ZoneInfo` (`datetime.combine(cur_date, local_time, tzinfo=tz)`) so DST preserves local wall-clock time; skips `exdates` and substitutes `overrides`.
  - `find_clashes(start_at, end_at, *, exclude_event_id=None)`: Returns overlapping occurrence IDs/titles.

#### `src/assistant/api/schemas.py` & `src/assistant/api/app.py`
- `schemas.py`: Request validation models (`TaskCreate`, `TaskUpdate`, `NoteCreate`, `NoteUpdate`, `RecurrenceInput`, `EventCreate`, `EventUpdate`, `FileWrite`).
- `app.py` (`create_app`):
  - `_RateLimiter.check(limit_per_minute)`: Monotonic 60-second sliding window raising `RateLimitError` (`429`).
  - `_hash_request(method, path, body)`: Canonical SHA-256 hash for idempotency checks.
  - Middleware `_guard_and_observe`: Assigns `X-Request-ID`, rejects payloads exceeding `max_request_bytes` (`413`), enforces rate limit (except `/api/v1/health`), wraps request in `run_tracker.track(run_id=req_id)`, and sets `X-Request-ID` & `X-API-Version: v1` headers.
  - Auth dependency `_require_auth`: Uses `HTTPBearer(auto_error=False)` + `secrets.compare_digest()`.
  - Routes:
    - Health & Evaluator Info: `GET /api/v1/health`, `GET /api/v1/system/info`, `POST /api/v1/seed`
    - Tasks: `POST /api/v1/tasks`, `GET /api/v1/tasks`, `GET /api/v1/tasks/{task_id}`, `PATCH /api/v1/tasks/{task_id}`, `DELETE /api/v1/tasks/{task_id}`
    - Notes & Search: `POST /api/v1/notes`, `GET /api/v1/notes`, `GET /api/v1/notes/{note_id}`, `PATCH /api/v1/notes/{note_id}`, `DELETE /api/v1/notes/{note_id}`, `POST /api/v1/notes/{note_id}/restore`, `GET /api/v1/notes/{note_id}/history`, `POST /api/v1/notes/{note_id}/restore/{target_version}`, `GET /api/v1/search`
    - Calendar: `POST /api/v1/events`, `GET /api/v1/events`, `PATCH /api/v1/events/{event_id}`
    - Files, Hooks & Retention: `GET /api/v1/files`, `GET /api/v1/files/content`, `POST /api/v1/files`, `DELETE /api/v1/files`, `GET /api/v1/hooks`, `GET /api/v1/retention/preview`, `POST /api/v1/retention/purge`

---

## 4. Database Design & Schema Reference (SQLite + Alembic)

### 4.1 Connection Safety & SQLite Configuration (`db/engine.py`)
Every SQLite connection runs three `PRAGMA` statements automatically:
- `PRAGMA foreign_keys=ON` — enforces `ON DELETE CASCADE` on `messages.conversation_id` (disabled by default in SQLite).
- `PRAGMA journal_mode=WAL` — Write-Ahead Logging lets readers query concurrently while a writer commits and protects against mid-write crashes.
- `PRAGMA busy_timeout=5000` — waits up to 5 seconds instead of failing immediately with `database is locked` when two async tasks write near the same moment.

### 4.2 Entity-Relationship Diagram

```mermaid
erDiagram
    conversations ||--o{ messages : "owns (ON DELETE CASCADE)"
    notes ||--o{ entity_links : "peer link"
    tasks ||--o{ entity_links : "peer link"
    events ||--o{ entity_links : "peer link"
    notes ||--o{ record_history : "version snapshots"
    tasks ||--o{ record_history : "version snapshots"
    events ||--o{ record_history : "version snapshots"
    notes ||--o| search_fts : "FTS5 synced"
    tasks ||--o| search_fts : "FTS5 synced"
    messages ||--o| search_fts : "FTS5 synced"

    notes {
        string id PK
        int version
        string title
        text content
        text summary
        text tags_json
        string rel_path
        datetime created_at
        datetime updated_at
        datetime deleted_at
        datetime expires_at
    }
    tasks {
        string id PK
        int version
        string title
        text description
        string status
        int priority
        datetime due_at
        datetime deleted_at
        datetime expires_at
    }
    events {
        string id PK
        int version
        string title
        string timezone
        datetime start_at
        datetime end_at
        text recurrence_json
        text exdates_json
        text overrides_json
        datetime deleted_at
        datetime expires_at
    }
    conversations {
        string id PK
        int version
        string title
        datetime deleted_at
        datetime expires_at
    }
    messages {
        string id PK
        int version
        string conversation_id FK
        string role
        text content
    }
    workflows {
        string id PK
        int version
        string name
        text definition_json
        boolean is_active
    }
    memory_facts {
        string id PK
        int version
        string subject
        text fact_text
        string source
        float confidence
    }
    entity_links {
        string id PK
        string source_type
        string source_id
        string target_type
        string target_id
        string link_kind
    }
    record_history {
        string id PK
        string entity_type
        string entity_id
        int version
        string operation
        text snapshot_json
        string changed_by
        datetime changed_at
    }
    idempotency_records {
        string key PK
        string method
        string path
        string request_hash
        int status_code
        text response_json
    }
    hook_deliveries {
        string id PK
        string hook_name
        string event_type
        text payload_json
        string status
        text detail
    }
    search_fts {
        string entity_type
        string entity_id
        string title
        string body
    }
```

### 4.3 Table-by-Table Field Dictionary (All 12 Tables)

#### 1. `notes` (`NoteRow`)
| Column | Type / Constraint | Purpose |
|---|---|---|
| `id` | `VARCHAR(64) PK` | UUID string identifier |
| `version` | `INTEGER NOT NULL DEFAULT 1` | Incremented on every edit/merge/delete/restore; enables optimistic concurrency |
| `title` | `VARCHAR(500) NOT NULL` | Note heading |
| `content` | `TEXT NOT NULL DEFAULT ''` | Full UTF-8 note body |
| `summary` | `TEXT NULL` | Auto-generated first line (<= 120 chars), added & backfilled in Alembic `0002` |
| `tags_json` | `TEXT NOT NULL DEFAULT '[]'` | JSON list of tags (union-merged on concurrent updates) |
| `rel_path` | `VARCHAR(500) NULL` | Relative file path (never absolute, so moving `data_dir` never breaks links) |
| `created_at`, `updated_at` | `DATETIME(timezone=True) NOT NULL` | UTC timestamps |
| `deleted_at` | `DATETIME(timezone=True) NULL` | Soft-delete timestamp (`NULL` = active; set = hidden from default reads & FTS5) |
| `expires_at` | `DATETIME(timezone=True) NULL` | Optional explicit TTL expiration timestamp |

#### 2. `tasks` (`TaskRow`)
| Column | Type / Constraint | Purpose |
|---|---|---|
| `id`, `version` | `VARCHAR(64) PK`, `INTEGER` | UUID + optimistic concurrency version |
| `title`, `description` | `VARCHAR(500)`, `TEXT` | Action item title & details (both indexed in `search_fts`) |
| `status` | `VARCHAR(32) DEFAULT 'open'` | `open`, `in_progress`, `completed`, `cancelled` |
| `priority` | `INTEGER DEFAULT 3` | Priority scale `1` (highest) to `5` (lowest) |
| `due_at` | `DATETIME(timezone=True) NULL` | Optional UTC deadline |
| `created_at`, `updated_at`, `deleted_at`, `expires_at` | `DATETIME(timezone=True)` | Audit, soft-delete & TTL timestamps |

#### 3. `events` (`EventRow`)
| Column | Type / Constraint | Purpose |
|---|---|---|
| `id`, `version` | `VARCHAR(64) PK`, `INTEGER` | UUID + optimistic version |
| `title`, `description` | `VARCHAR(500)`, `TEXT` | Calendar event title & notes |
| `timezone` | `VARCHAR(100) DEFAULT 'UTC'` | IANA timezone (e.g. `Asia/Kolkata`, `America/New_York`) used for DST expansion |
| `start_at`, `end_at` | `DATETIME(timezone=True) NOT NULL` | Stored in UTC; supports midnight-crossing spans |
| `recurrence_json` | `TEXT NULL` | Added in `0003`: JSON `{freq, interval, count, until}` |
| `exdates_json` | `TEXT NOT NULL DEFAULT '[]'` | Added in `0003`: ISO date strings (`YYYY-MM-DD`) skipped when expanding occurrences |
| `overrides_json` | `TEXT NOT NULL DEFAULT '{}'` | Added in `0003`: per-date single-occurrence reschedules/title overrides |
| `created_at`, `updated_at`, `deleted_at`, `expires_at` | `DATETIME(timezone=True)` | Audit, soft-delete & TTL timestamps |

#### 4. `conversations` (`ConversationRow`) & 5. `messages` (`MessageRow`)
- `conversations`: `id` (PK), `version`, `title`, `created_at`, `updated_at`, `deleted_at`, `expires_at`.
- `messages`: `id` (PK), `version`, `conversation_id` (`FK -> conversations.id ON DELETE CASCADE`, indexed `ix_messages_conversation_id`), `role` (`user`/`assistant`/`system`/`tool`), `content` (indexed in `search_fts`), audit/soft-delete/TTL timestamps.

#### 6. `workflows` (`WorkflowRow`) & 7. `memory_facts` (`MemoryFactRow`)
- `workflows`: `id` (PK), `version`, `name`, `description`, `definition_json`, `is_active`, audit/soft-delete/TTL timestamps (prepares storage for M9).
- `memory_facts`: `id` (PK), `version`, `subject`, `fact_text`, `source`, `confidence` (`float`), audit/soft-delete/TTL timestamps (prepares storage for M7).

#### 8. `entity_links` (`EntityLinkRow`)
- Columns: `id` (PK), `source_type`, `source_id`, `target_type`, `target_id`, `link_kind`, `created_at`.
- Indexes: `ix_entity_links_source(source_type, source_id)` and `ix_entity_links_target(target_type, target_id)`.
- **Purpose:** Polymorphic peer edges (`note <-> task`, `note <-> event`). Deleting one side unlinks only the edge so the partner stays safe.

#### 9. `record_history` (`RecordHistoryRow`)
- Columns: `id` (PK), `entity_type`, `entity_id`, `version`, `operation` (`create`/`update`/`merge`/`soft_delete`/`restore`), `snapshot_json`, `changed_by`, `changed_at`.
- Index: `ix_record_history_entity(entity_type, entity_id, version)`.
- **Purpose:** Append-only history backing both `GET /notes/{id}/history`, `restore_note_version()`, and 3-way merge base lookup.

#### 10. `idempotency_records` (`IdempotencyRecordRow`, Alembic `0003`)
- Columns: `key` (PK, from `Idempotency-Key` header), `method`, `path`, `request_hash` (SHA-256), `status_code`, `response_json`, `created_at`.

#### 11. `hook_deliveries` (`HookDeliveryRow`, Alembic `0003`)
- Columns: `id` (PK), `hook_name`, `event_type`, `payload_json`, `status` (`succeeded`/`failed`), `detail`, `delivered_at`.

#### 12. `search_fts` (SQLite FTS5 Virtual Table) & `alembic_version`
- `search_fts`: `entity_type UNINDEXED`, `entity_id UNINDEXED`, `title`, `body` using `tokenize='unicode61'` for full UTF-8/Hindi/English keyword search ranked with `bm25(search_fts)`.
- `alembic_version`: Managed by Alembic (`version_num`), currently `"0003"`.

---

## 5. Business Logic Deep Dive (Big & Small Rules)

### Big Logic 1: Layered Settings, Typo Protection & Atomic Reload (`config.py`)
1. **Precedence:** Built-in defaults < flat `config.toml` < `ASSISTANT_*` environment variables < explicit `overrides`.
2. **Typo Detection:** Unknown `ASSISTANT_*` env vars and unknown config keys raise `ConfigurationError` with a `difflib.get_close_matches` hint (e.g., `ASSISTANT_LOG_LEVL` -> `Did you mean 'ASSISTANT_LOG_LEVEL'?`).
3. **Protected OS Guard:** `_validate_safe_directory()` blocks `/` and drive roots (`C:\`) plus `Windows`, `Program Files`, `ProgramData`, `/etc`, `/usr`, `/bin`, `/sbin`, `/System`, `/Library`.
4. **Atomic Reload:** `SettingsManager.reload()` validates the full candidate first; if any `RESTART_REQUIRED` field (`data_dir`, `api_token`, `allowed_workspaces`, etc.) changed, it raises `RestartRequiredError` under an `RLock` and keeps active settings intact.

### Big Logic 2: Optimistic Concurrency & 3-Way Git-Style Merge (`repositories.py`)
When Writer A and Writer B both read a note at `version = 1`:
1. Writer A saves first with `expected_version = 1`. Because `1 == current.version`, it updates cleanly to `version = 2` and writes a `v2` snapshot to `record_history`.
2. Writer B saves next with stale `expected_version = 1`. Because `1 != 2`, `_three_way_merge()` loads the **`v1` snapshot (`base`)** from `record_history` and compares `base` vs `current (v2)` vs `incoming`:
   - If only one writer modified a field, that change is accepted cleanly (auto-merge).
   - If both writers modified a list (`tags` or `exdates`), lists are union-merged without duplicates (`dict.fromkeys`).
   - If both writers modified the same text field (`title`, `content`, `description`) differently:
     - With `on_conflict="auto_merge"` (default), both edits are preserved inside explicit git markers (`<<<<<<< current (v2) ... ======= ... >>>>>>> incoming (from v1)`) and `had_conflict=True` is returned.
     - With `on_conflict="raise"`, `ConflictError` (`409`) is raised so strict callers can reject stale edits.
3. Restoring an earlier state (`restore_note_version`) reads that snapshot from `record_history` and creates a **new** version (`v+1`, `operation="restore"`), never erasing audit history.

### Big Logic 3: Unified FTS5 Search Synchronization (`repositories.py`)
- Keeping separate `LIKE` scans across 3 tables is slow and inconsistent. Instead, `search_fts` indexes `notes`, `tasks`, and `messages` in one virtual table with `tokenize='unicode61'`.
- Every repository mutation calls `_sync_fts()` (delete old entry by `(entity_type, entity_id)` + insert latest `title` and `body`).
- Every soft-delete (`soft_delete_note`, `soft_delete_task`) and hard-delete calls `_delete_fts()` so deleted items immediately vanish from search results — and `restore_note()` re-indexes into `search_fts` immediately.

### Big Logic 4: Recurring Events, DST Transitions, Exceptions & Clash Hints (`services/calendar.py`)
1. Storing a weekly event as `start_at + timedelta(days=7)` breaks across Daylight Saving Time because UTC shifts local wall-clock time by an hour.
2. Instead, `CalendarService.list_occurrences()` iterates calendar dates (`_advance_date` for `daily`, `weekly`, `monthly`), extracts the local wall-clock time (`local_start.timetz()`), and executes `datetime.combine(cur_date, local_time, tzinfo=ZoneInfo(event.timezone))` — so a 9:00 AM meeting stays 9:00 AM before and after DST!
3. Dates in `exdates` are skipped; dates present in `overrides` swap in the rescheduled `start_at`/`end_at`/`title` for that week only.
4. `find_clashes()` compares `[start, end]` overlap (`occ_start < req_end and occ_end > req_start`) and returns non-blocking `clash_hints` on create/update.

### Big Logic 5: Workspace File Boundary (`services/files.py`)
1. `WorkspaceBoundary` starts **closed** (`allowed_workspaces = ()` denies all file operations).
2. `resolve_safe_path(target_path)` resolves symlinks and `..` segments via `Path.expanduser().resolve()` and verifies `candidate == root or candidate.is_relative_to(root)` for at least one allowed folder; anything outside raises `AccessDeniedError` (`403`).
3. `list_files()` also resolves every child symlink so a symlink pointing outside the workspace is filtered out.

### Big Logic 6: Durable HTTP Idempotency (`api/app.py`)
1. When a caller passes `Idempotency-Key` on `POST` or `PATCH`, `_hash_request()` computes a canonical SHA-256 of `(method, path, body)`.
2. `_idempotent()` checks SQLite `idempotency_records`:
   - Key absent → executes service call, saves `(status_code, response_json, request_hash)`, returns result.
   - Key present + hash matches → immediately returns the saved `(status_code, response)` without re-running business logic or hooks.
   - Key present + hash differs → raises `409 ConflictError` to block accidental key reuse with different data.

### Small Business Logics (Quick Reference)
- **Link Deletion Rules:** `conversations -> messages` uses `ON DELETE CASCADE` (messages belong to one chat); peer `entity_links` call `_unlink_all()` so deleting a task never deletes a linked note or meeting.
- **Retention & TTL (`RetentionPolicy`):** Records keep forever unless `expires_at` is set or soft-deleted past `soft_deleted_ttl_days` (30 days); `preview_expiring(within_days)` lets users inspect before calling `purge_expired()`.
- **Isolated Event Hooks (`EventHookBus`):** Callbacks run inside `try/except`; if a local script raises an error, the failure is recorded in `hook_deliveries` (`status="failed"`, `detail=...`) without rolling back the saved task or event.
- **Middleware Guards:** `_guard_and_observe` checks `Content-Length` + actual body bytes (`413`), enforces 60s sliding-window rate limits (`429`, bypassing `/health`), binds `X-Request-ID` into `RunTracker.track(run_id=...)`, and sets `X-API-Version: v1`.
- **Safe Error Responses:** `AssistantError` & `ValueError` handlers scrub secrets/tokens via `redact_sensitive_data()` and never leak stack traces.

---

## 6. Automated Test Suite (`tests/`)

All **42 offline tests** use isolated `tmp_path` directories and never modify real user data:
- `tests/test_config.py`: Precedence, TOML parsing, unknown key/bool errors, atomic runtime vs. restart reload.
- `tests/test_logging_setup.py`: JSON logs, `run_id`, secret/traceback redaction.
- `tests/test_observability.py`: Run completion, failure propagation, unique IDs.
- `tests/unit/test_db_foundation.py`: Async SQLite URLs, `PRAGMA foreign_keys` & `busy_timeout`, `AsyncSession` creation.
- `tests/integration/test_m1_foundation.py` & `test_m1_gaps.py`: M1 logging/run correlation, protected OS dirs, UNIX timestamps, `ASSISTANT_*` env typo hints.
- `tests/integration/test_m2_data_layer.py`: Alembic `0001 -> 0002 (backfill) -> 0001 -> 0003`, all 6 entity CRUDs, CASCADE vs. peer unlink, FTS5 multilingual search, 3-way merge & restore, soft-delete + TTL preview/purge.
- `tests/integration/test_m3_api.py`: `TestClient` auth (`403`), `/system/info`, traversal blocks, `Idempotency-Key` (`201`/`409`), history/restore endpoints, DST recurring events + `exdates`/`overrides` + clashes, `413`/`429`, hooks, and `X-Request-ID` observability.

---

## 7. Evaluator (Prof) Oral Q&A Cheat Sheet

Use these concise talking points when walking the evaluator through the project without notes:

1. **Why SQLite + WAL instead of Postgres/Redis?**
   - Assignment ground rules require SQLite only (single-machine local tool, zero external DB servers). Enabling `PRAGMA journal_mode=WAL`, `foreign_keys=ON`, and `busy_timeout=5000` lets concurrent readers query while writes commit safely.
2. **Why `aiosqlite` + `AsyncSession` instead of synchronous SQLite?**
   - FastAPI (`M3`) and streaming/background jobs (`M4`) run inside an `asyncio` event loop; async SQLAlchemy prevents database I/O from blocking concurrent HTTP/WebSocket handlers.
3. **Why put `TaskService`, `NoteService`, `CalendarService`, and `FileService` outside `api/app.py`?**
   - So business rules, hooks, and file boundaries are transport-agnostic. FastAPI routes call them in M3, and LangGraph agents will call the exact same Python services directly in M5+ without duplicating validation or going over HTTP.
4. **Why use Alembic instead of `Base.metadata.create_all()`?**
   - `create_all()` cannot evolve existing databases or roll back safely. Alembic tracks schema revisions (`0001`–`0003`) in `alembic_version`, supports SQLite `ALTER TABLE` rollbacks via `render_as_batch=True`, and handles data migrations like `0002_note_summary_backfill`.
5. **What happens when two writers edit the same note or task at the same time?**
   - Every record carries an integer `version`. If `expected_version != current.version`, `AssistantRepository` fetches the caller's base snapshot from `record_history` and runs a 3-way merge: non-overlapping fields auto-merge cleanly, `tags` union-merge, and overlapping text edits either wrap both changes in git-style conflict markers (`auto_merge`) or return `409 Conflict` (`on_conflict="raise"`).
6. **Why does deleting a conversation remove its messages, while deleting a task keeps a linked note?**
   - Messages belong exclusively to one conversation (`ON DELETE CASCADE` foreign key). Notes, tasks, and events are independent peer entities linked through `entity_links`, so deleting one calls `_unlink_all()` instead of deleting the linked partner.
7. **Why do you remove soft-deleted records from `search_fts`?**
   - Users searching with `GET /api/v1/search` expect trashed notes/tasks not to appear. `_delete_fts()` clears them on `soft_delete`, and `restore_note()` immediately re-indexes them via `_sync_fts()`.
8. **How do recurring meetings handle Daylight Saving Time (DST) and moving just one week?**
   - Storing fixed 7-day UTC deltas drifts by 1 hour across DST. `CalendarService` advances calendar dates locally and combines date + wall-clock time using `ZoneInfo(timezone)` (`America/New_York`, `Asia/Kolkata`, etc.), skipping `exdates` and swapping per-date `overrides`.
9. **How do you guarantee a script or client retry won't execute a `POST` twice or escape allowed folders?**
   - Writes with `Idempotency-Key` store a SHA-256 hash of `(method, path, body)` and the response in SQLite `idempotency_records` (replays return cached JSON; differing payloads with the same key return `409`). File calls pass through `WorkspaceBoundary.resolve_safe_path()`, which resolves `..` and symlinks and verifies `is_relative_to()` inside `allowed_workspaces` (defaulting to deny-all).
10. **Can someone sitting on the same Wi-Fi access this assistant?**
    - No by default: `Settings.api_host` binds `127.0.0.1` (loopback only), and all non-health endpoints require constant-time `Authorization: Bearer <api_token>` verification.

---

## 8. Planned Architecture & Logic for Future Milestones (M4–M10)

The table below defines how each upcoming milestone builds cleanly onto M1–M3 without rewriting earlier layers:

### Milestone 4 — Concurrent Work, Streaming & Background Jobs
- **What & Why:** Keep the API responsive under slow LLM/import workloads, stream outputs live with client cancellation, persist background jobs across crashes, and schedule recurring jobs across timezones/sleeps.
- **Planned Design:**
  - `src/assistant/jobs/`: SQLite `background_jobs` & `scheduled_jobs` tables (via Alembic `0004`), storing `priority`, `status`, `attempts`, `next_run_at`, exponential backoff delay, dead-letter handling, and **missed-job policies** (`run_late`, `drop`, `merge`).
  - `asyncio.Semaphore` concurrency limiter driven by a runtime-reloadable `Settings` limit so background bursts never starve interactive HTTP calls.
  - FastAPI SSE (`StreamingResponse`) + WebSocket `/api/v1/stream` endpoint broadcasting a unified live progress feed (including job states & partial tokens) and honoring disconnect/`POST /jobs/{id}/cancel`.
  - Chunked resumable upload endpoint checking magic bytes/size limits with cancellation; M1 `RunTracker` logs job start/retry/finish/failure.

### Milestone 5 — LLM Gateway & First Assistants
- **What & Why:** Route **all** model calls through one controlled gateway built with LangChain/LangGraph so API keys, retries, cross-provider fallbacks, model validation, and costs are never scattered across features.
- **Planned Design:**
  - `src/assistant/llm/`: `ModelRegistry` (SQLite table of providers/models + input/output per-token pricing) + `LLMGateway` (reads provider API keys strictly from env/secrets, never saves keys in DB/logs/API responses).
  - Default-model switching guard: blocks unavailable/disabled models (`400`) and returns a warning when switching to a notably more expensive/stronger model.
  - Configurable `retry_count`, `backoff`, and ordered `fallback_models` from `Settings`; emits structured `ExhaustedFallbacksError` listing every attempt if all fail.
  - `llm_usage_records` table recording input/output payloads, token counts, computed USD cost (per attempt + total), and status.
  - Assistants (`GeneralChatAssistant`, `PersonalisedAssistant`, `CalendarAssistant`, `TaskAssistant`) invoking M3 `CalendarService`/`TaskService` directly as tools — tested offline with deterministic fake/mock chat models.

### Milestone 6 — Knowledge & RAG
- **What & Why:** Let assistants answer questions over user documents inside M3 `allowed_workspaces` with source citations and crash-resilient incremental indexing.
- **Planned Design:**
  - `src/assistant/rag/`: Document ingestion runs as M4 background jobs (supporting `.txt`, `.md`, `.pdf`, `.csv`/tabular data), strictly filtered through M3 `WorkspaceBoundary`.
  - Incremental hash-based tracking (`indexed_files` table with content SHA-256 + status) so crashed imports resume without re-embedding unchanged files; supports full index rebuild/recovery if damaged.
  - Local vector store (SQLite-backed embeddings or local Chroma/FAISS under `<data_dir>/vectors/`) paired with M2 FTS5 keyword search → Reciprocal Rank Fusion (RRF) re-ranker exposing score breakdown explanations.
  - Contradiction detector comparing overlapping claims across documents (e.g., Lumora Charter v1 vs. v2) and surfacing conflicts rather than silently picking one.
  - Offline retrieval quality benchmark (`Recall@K` / `MRR`) + Document QA, Multi-Doc Research, and Tabular QA assistants citing sources and abstaining when evidence is absent.

### Milestone 7 — LangGraph Assistants & Long-Term Memory
- **What & Why:** Build stateful, interruptible multi-step LangGraph workflows and user-inspectable long-term memory.
- **Planned Design:**
  - SQLite-backed LangGraph `SqliteSaver` checkpointer enabling pause/resume across restarts, time-travel replay, state branching, and side-by-side run comparison, streaming step progress to M4's live feed.
  - **Deliverable Workflows:**
    1. *Meeting Notes Analyzer:* Transcript → idempotent action items via M3 `TaskService` (so re-running doesn't duplicate tasks), speaker attribution, cross-meeting commitment tracking.
    2. *HTML Presentation Creator:* Document/topic → single self-contained HTML artifact (`<data_dir>/artifacts/`) using composable brand templates and inline SVG/Canvas charts.
    3. *Email Preparation Assistant:* Drafts safe replies/summaries (never sends mail directly), flagging suspicious instructions.
  - **Long-Term Memory Manager (`memory_facts`):** Deduplication, conflict resolution, provenance (`source_type`, `source_id`, `confidence`), and `"why do you believe this?"` provenance explanations.

### Milestone 8 — Safety, Control & Trust
- **What & Why:** Protect against prompt injection, unauthorized actions, accidental overspending, PII leaks, and incomplete data deletion.
- **Planned Design:**
  - `src/assistant/safety/`: Content sanitizer separating untrusted retrieved text (`mail`, `docs`, `web clips`) from system instructions (prompt-injection guardrail).
  - Settings-driven `PolicyEngine` checking per-assistant permissions + folder limits before every tool call, supporting **Dry-Run Mode** (preview diff without executing) and LangGraph `interrupt()` human approval gates.
  - Reversible PII pseudonymizer masking personal details (names, addresses, bank refs) consistently across outbound LLM prompts and restoring them locally on response.
  - Tamper-evident hash-chained audit log (`audit_logs`), unusual spend/file-access anomaly alerts, complete portable data export (`zip`/`json`), verified permanent erasure (`forget_all`) across DB + history + memory + backups + vector store, and a documented local API security review.

### Milestone 9 — Multi-Agent Coordination & Workflow Creator
- **What & Why:** Unified natural-language entry point routing across specialized assistants, user-extensible assistants/plugins, MCP tools, and reusable workflows.
- **Planned Design:**
  - `SupervisorRouter` classifying intents (single-agent, multi-agent parallel/sequential handoff, or "none fits") and recording user routing corrections in memory.
  - User-defined custom assistants & restricted plugins confined inside M8-sandboxed folders.
  - External MCP server client adapter routing every outside tool call through M8 `PolicyEngine` + approval gates.
  - Versioned `WorkflowDefinition` DSL supporting variables, conditions, loops, and sub-workflows (stored in M2 `record_history`), tested via M8 dry-run simulation, triggered by M4 schedules, M3 `EventHookBus`, or local inbox folder watchers, with approval timeouts/escalation and compensation/undo steps on mid-run failure.

### Milestone 10 — Monitoring, Evaluation & Shipping
- **What & Why:** Prove reliability, quality, recovery, cost predictability, and shippable installation for a brand-new user.
- **Planned Design:**
  - Trace explorer CLI + API querying M1–M9 runs, tool calls, token costs, and durations by `run_id`.
  - Automated evaluation harness across ≥5 assistant categories (including LLM-as-a-judge checks, statistical pass/fail gating, and M5 prompt-version A/B comparison).
  - Usage/cost forecaster ("what-if" budget estimator), opt-in local crash reports, fault-injection recovery tests (mid-write crashes, corrupted files, slow/failing LLMs against defined RTO/RPO targets), dependency/security audit (`docs/security-findings.md`), full CLI (`assistant`), CI quality checks, and clean user onboarding docs.
