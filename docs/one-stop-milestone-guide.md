# Local Desktop Assistant — One-Stop Milestone Reference (M1–M7)

> **Purpose:** Single complete engineering & evaluation guide for **Milestones 1 through 7** of `D:\Projects\Assignment Deloitte`. Every module, workflow diagram, business rule, data flow, database table, and **Why / How / When** decision below maps directly to the implemented code and tests (`53 passed`).
> For copy-paste Swagger UI requests during live demos, see [swagger-demo-guide.md](file:///D:/Projects/Assignment%20Deloitte/docs/swagger-demo-guide.md) and [README.md](file:///D:/Projects/Assignment%20Deloitte/README.md).

---

## 1. Whole-System Architecture & Non-Negotiable Ground Rules

1. **Local-First Execution:** User files, SQLite database, JSON logs, run traces, knowledge chunks, and LangGraph checkpoints stay strictly under local paths (`ASSISTANT_DATA_DIR`, currently `./data`).
2. **Only LLM Calls Leave the Machine:** Starting in M5, outbound network traffic goes strictly to the configured LLM provider (`anthropic` via `ANTHROPIC_API_KEY`, or offline `mock:echo-mini`).
3. **SQLite-Only Persistence:** Zero external Postgres, Redis, Celery, or hosted vector databases. Everything runs inside SQLite (`assistant.db`) in WAL mode.
4. **Single Local Bearer Token:** Local loopback HTTP API (`127.0.0.1:8000`) authenticated via `Authorization: Bearer <ASSISTANT_API_TOKEN>`.
5. **Secrets Stay Out of Code, DB, Logs & APIs:** Keys load strictly from `.env` / environment variables and are scrubbed before logging, persistence, or HTTP error responses.
6. **Offline Deterministic Testability:** All 53 pytest checks run completely offline against temporary SQLite DBs (`tmp_path`) and deterministic mock chat models.

```mermaid
flowchart TD
    User["Client or Swagger UI (/docs)"] -->|"Bearer Token + X-Request-ID + Idempotency-Key"| MW["FastAPI Middleware: Size Limit (413) and Rate Limit (429)"]
    MW -->|"Correlates request"| Obs["M1: RunTracker (data/runs/runs.jsonl) and JSON Logs"]
    MW --> Auth["M3: HTTPBearer Auth (constant-time compare)"]
    Auth --> API["M3-M7 FastAPI Routes (/api/v1/*)"]

    API --> Svc["M3 Isolated Services: Task, Note, Calendar, File + WorkspaceBoundary"]
    API --> Jobs["M4 Background Jobs, Schedules, Uploads, Cache and LiveProgressFeed"]
    API --> RAG["M6 Prototype: KnowledgeService (Hybrid Search + Citations)"]
    API --> WF["M7 Prototype: MeetingAnalyzerService (LangGraph) and MemoryControlService"]
    API --> Orch["M5 Assistants: general, personalised, calendar, task"]

    Orch -->|"Tool calls"| Svc
    WF -->|"Idempotent tasks"| Svc
    Orch -->|"All model prompts"| GW["M5 Single LLMGateway + ModelRegistry"]
    RAG -->|"Cited synthesis"| GW
    WF -->|"Extract and Critique"| GW
    GW -->|"Only external traffic (if API key set)"| LLM["Anthropic Claude Haiku 5.5 or Local Mock Fallback"]

    Svc --> Repo["M2 AssistantRepository (AsyncSession)"]
    Repo --> DB["SQLite WAL DB (data/assistant.db) + FTS5 + Alembic 0001-0006"]
    Jobs --> DB
    RAG --> DB
    WF -->|"SQLiteCheckpointSaver"| DB
    Svc -->|"Path boundary check"| WS["Allowed Workspace (data/workspace)"]
```

---

## 2. Complete SQLite Database Design (`alembic/` `0001` → `0006`)

All migrations run automatically via `upgrade_db(db_path)` in [main.py](file:///D:/Projects/Assignment%20Deloitte/main.py) and use Alembic `render_as_batch=True` so SQLite `ALTER TABLE` rollbacks work cleanly.

### Migration History
| Revision | File | Purpose |
| :--- | :--- | :--- |
| `0001` | [0001_initial_schema.py](file:///D:/Projects/Assignment%20Deloitte/alembic/versions/0001_initial_schema.py) | Core M2 tables (`notes`, `tasks`, `events`, `conversations`, `messages`, `workflows`, `memory_facts`, `entity_links`, `record_history`) + FTS5 `search_fts`. |
| `0002` | [0002_note_summary_backfill.py](file:///D:/Projects/Assignment%20Deloitte/alembic/versions/0002_note_summary_backfill.py) | Adds `notes.summary` column and backfills first-line summaries on existing rows. |
| `0003` | [0003_m03_tables.py](file:///D:/Projects/Assignment%20Deloitte/alembic/versions/0003_m03_tables.py) | Adds M3 `idempotency_records` and `hook_deliveries`. |
| `0004` | [0004_m04_jobs_uploads_cache.py](file:///D:/Projects/Assignment%20Deloitte/alembic/versions/0004_m04_jobs_uploads_cache.py) | Adds M4 `background_jobs`, `scheduled_jobs`, `upload_sessions`, and `response_cache`. |
| `0005` | [0005_m05_llm_gateway.py](file:///D:/Projects/Assignment%20Deloitte/alembic/versions/0005_m05_llm_gateway.py) | Adds M5 `llm_models` and `llm_usage_records`. |
| `0006` | [0006_m6_m7_prototype.py](file:///D:/Projects/Assignment%20Deloitte/alembic/versions/0006_m6_m7_prototype.py) | Adds M6 `knowledge_chunks` and M7 `langgraph_checkpoints` + `langgraph_writes`. |

### Entity-Relationship Overview

```mermaid
erDiagram
    CONVERSATIONS ||--o{ MESSAGES : "ON DELETE CASCADE"
    NOTES ||--o{ RECORD_HISTORY : "version snapshots"
    TASKS ||--o{ RECORD_HISTORY : "version snapshots"
    EVENTS ||--o{ RECORD_HISTORY : "version snapshots"
    MEMORY_FACTS {
        string id PK
        int version
        string subject
        text fact_text
        string source
        float confidence
        datetime deleted_at
    }
    KNOWLEDGE_CHUNKS {
        string id PK
        string file_path
        string file_hash
        int chunk_index
        text content
        text vector_json
    }
    LANGGRAPH_CHECKPOINTS ||--o{ LANGGRAPH_WRITES : "thread_id + checkpoint_id"
    LLM_MODELS ||--o{ LLM_USAGE_RECORDS : "tracks every attempt and cost"
```

---

## 3. Milestone-by-Milestone Architecture, Workflows & Decisions

---

### Milestone 1 — Foundation, Configuration, Logging & Observability
**Files:** [config.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/config.py), [logging_setup.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/logging_setup.py), [observability.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/observability.py), [errors.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/errors.py)

#### Workflow Diagram
```mermaid
flowchart LR
    Sources["Defaults -> TOML -> ASSISTANT_* Env -> Explicit Overrides"] --> Validate["Settings._validated() + _validate_safe_directory()"]
    Validate -->|"Invalid key or OS dir"| Err["ConfigurationError (with difflib typo hint)"]
    Validate -->|"Valid"| Mgr["SettingsManager (RLock)"]
    Mgr -->|"Runtime reload"| Split{"Field in RUNTIME_MUTABLE?"}
    Split -->|"Yes"| Swap["Atomic settings swap"]
    Split -->|"No (RESTART_REQUIRED)"| Reject["RestartRequiredError (active settings unchanged)"]
    Mgr --> Log["configure_logging(): RedactionFilter -> JSONFormatter -> data/logs/app.log"]
    Mgr --> Track["RunTracker.track(): records run_id, ISO + UNIX timestamps, duration, status -> data/runs/runs.jsonl"]
```

#### Functionalities, Business Logic & Data Flow
1. **Strict Multi-Source Precedence (`Settings.from_sources`):** Loads `defaults < config.toml < ASSISTANT_* env < run overrides`. Unknown keys in TOML, env, or overrides raise `ConfigurationError` with closest-match suggestions (`difflib.get_close_matches`).
2. **Protected Directory Guard (`_validate_safe_directory`):** Rejects drive/filesystem roots (`/`, `C:\`) and protected OS folders (`C:\Windows`, `Program Files`, `/etc`, `/usr`, `/bin`, etc.) so `data_dir` or `allowed_workspaces` can never corrupt OS files.
3. **Runtime-Safe Reload (`SettingsManager.reload`):** Splits fields into `RUNTIME_MUTABLE` (such as `log_level`, `rate_limit_per_minute`, `max_upload_bytes`, `llm_retry_count`, `llm_fallback_models`) and `RESTART_REQUIRED` (`data_dir`, `api_host`, `api_port`, `api_token`, `allowed_workspaces`). Rejects unsafe mid-flight mutations atomically.
4. **Secret-Safe JSON Logging & Local Traces:** `RedactionFilter` strips `password=`, `secret=`, `token=`, `api_key=`, and `Bearer ...` before writing JSON lines with both ISO-8601 and `timestamp_unix`. `RunTracker` logs every run (`run_id`, start/end timestamps, duration, status, cost) to `data/runs/runs.jsonl`.

#### Architectural Decisions (Why / How / When)
- **Why** separate `RUNTIME_MUTABLE` vs `RESTART_REQUIRED`? Changing logging verbosity or LLM retry counts live is safe, whereas moving `data_dir` or rotating `api_token` mid-request breaks active DB connections and auth.
- **How** are secrets kept out of logs? A regex redaction pass runs inside `logging_setup.py` and again on exception strings in API/gateway handlers.
- **When** does it run? On startup in `create_default_app()`, on every HTTP request via `_guard_and_observe`, and on `PATCH /api/v1/llm/settings`.

---

### Milestone 2 — Async SQLite Data Layer, Migrations, FTS5, Merge & TTL
**Files:** [engine.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/db/engine.py), [models.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/db/models.py), [repositories.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/db/repositories.py), [migrations.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/db/migrations.py), [seed.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/db/seed.py)

#### Workflow Diagram
```mermaid
flowchart TD
    Caller["Service or Assistant Tool"] --> Repo["AssistantRepository (AsyncSession + WAL)"]
    Repo -->|"Version matches"| Write["Update row + increment version"]
    Repo -->|"expected_version != row.version"| Base["Fetch base snapshot from record_history"]
    Base --> Merge["_three_way_merge()"]
    Merge -->|"Non-overlapping fields or tag union"| Write
    Merge -->|"Conflict + on_conflict='raise'"| Err409["ConflictError (409)"]
    Merge -->|"Conflict + on_conflict='auto_merge'"| Markers["Wrap git conflict markers (<<<<<<< / ======= / >>>>>>>)"]
    Markers --> Write
    Write --> History["Append snapshot to record_history"]
    Write --> FTS["Sync search_fts (FTS5 unicode61)"]
```

#### Functionalities, Business Logic & Data Flow
1. **Async SQLite Engine (`engine.py`):** Configures `sqlite+aiosqlite` with `PRAGMA foreign_keys=ON`, `PRAGMA journal_mode=WAL`, and `PRAGMA busy_timeout=5000` on every connection so concurrent async HTTP requests and background workers don't collide on `database is locked`.
2. **All 6 Core Entities + Linking Semantics:** `notes`, `tasks`, `events`, `conversations` + `messages`, `workflows`, and `memory_facts`.
   - `conversations -> messages` uses `ON DELETE CASCADE` (messages belong strictly to one conversation).
   - Cross-entity links (`entity_links`) unlink via `_unlink_all()` instead of cascading (deleting a task never deletes a linked note).
3. **Full-Text Search (`search_fts`):** SQLite `FTS5` with `tokenize='unicode61'` and `bm25()` ranking across `note`, `task`, and `message`. Soft-deleted rows are removed immediately from `search_fts` and re-added on `restore_note()`.
4. **Optimistic Concurrency & 3-Way Git-Style Merge:** Every write checks `expected_version`. Stale edits compare `incoming` vs `base` snapshot in `record_history`: non-overlapping fields auto-merge, lists (`tags`) union-merge, and overlapping text either injects conflict markers (`auto_merge`) or raises `ConflictError` (`raise`).
5. **Audit History, Soft Delete & TTL (`RetentionPolicy`):** Every mutation appends a JSON snapshot to `record_history`, enabling `restore_note_version()`. `RetentionPolicy` supports `preview_expiring()` and `purge_expired()`.
6. **Lumora Systems Seed Data (`seed.py`):** Idempotently populates realistic March 2026 sample notes, tasks, events, conversations, workflow, and memory fact on an empty DB.

#### Architectural Decisions (Why / How / When)
- **Why** Alembic + `render_as_batch=True` instead of `create_all()`? Enables safe forward migrations, data backfills (`0002`), and clean SQLite downgrades (`ALTER TABLE` batch rebuilds).
- **How** are data flows isolated? Only `AssistantRepository` touches SQLAlchemy ORM rows and raw FTS5 SQL; callers receive plain dicts / `MergeOutcome`.
- **When** does 3-way merge execute? Whenever two clients edit the same note, task, or event concurrently with an older `expected_version`.

---

### Milestone 3 — Isolated Service Layer, Workspace Boundary & FastAPI HTTP API
**Files:** [records.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/services/records.py), [calendar.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/services/calendar.py), [files.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/services/files.py), [hooks.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/services/hooks.py), [app.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/api/app.py), [schemas.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/api/schemas.py)

#### Workflow Diagram
```mermaid
sequenceDiagram
    participant C as Client / Swagger UI
    participant MW as Size and Rate Limit Middleware
    participant Auth as HTTPBearer (_require_auth)
    participant Idem as Idempotency Check (SQLite)
    participant Svc as Domain Service + EventHookBus
    participant DB as SQLite / WorkspaceBoundary

    C->>MW: POST /api/v1/tasks (Idempotency-Key + Bearer token)
    MW->>Auth: Body <= max_request_bytes and hits <= rate_limit
    Auth->>Idem: Constant-time token match
    alt Key exists with same payload hash
        Idem-->>C: Return cached HTTP response (no duplicate write)
    else Key exists with different payload
        Idem-->>C: 409 Conflict
    else New request
        Idem->>Svc: TaskService.create()
        Svc->>DB: Save row + append hook_deliveries
        Svc-->>C: 201 Created + X-Request-ID header
    end
```

#### Functionalities, Business Logic & Data Flow
1. **Transport-Agnostic Services:** `TaskService`, `NoteService`, `CalendarService`, and `FileService` enforce all rules and fire `EventHookBus` events (`task.created`, `task.completed`, `event.created`, etc.) logged to `hook_deliveries`. Both HTTP routes and M5/M7 LangGraph agents invoke these exact same Python services.
2. **Workspace Boundary (`WorkspaceBoundary`):** Defaults to empty deny-all if unconfigured. `resolve_safe_path()` resolves `..` and symlinks and verifies `candidate == root or candidate.is_relative_to(root)`, blocking escapes with `403 access_denied`.
3. **Calendar DST Recurrence & Clashes (`CalendarService`):** Advances local dates cleanly (`daily`/`weekly`/`monthly`) and pairs each date with local wall-clock time via `ZoneInfo(timezone)` so DST shifts never move a `09:00` meeting to `08:00` or `10:00`. Skips `exdates`, swaps `overrides`, and flags overlapping events (`clash_hints`).
4. **API Hardening:** Constant-time `HTTPBearer` token auth, SQLite-backed `Idempotency-Key` SHA-256 verification, sliding 60-second `_RateLimiter` (`429`), request body byte limit (`413`), and `X-Request-ID` propagation into `RunTracker`.

#### Architectural Decisions (Why / How / When)
- **Why** keep business logic in `services/` rather than FastAPI route functions? Agents in M5 and M7 call `TaskService`/`CalendarService` directly inside Python without going through HTTP while preserving hooks and validation.
- **How** are duplicate retries prevented? `idempotency_records` persists `(key, request_hash, status_code, response_json)` inside SQLite so even server restarts don't lose idempotency guarantees.
- **When** are boundary checks run? Before every file read, write, delete, upload, or RAG index/retrieval operation.

---

### Milestone 4 — Background Jobs, Schedules, Streaming, Uploads & Cache
**Files:** [queue.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/jobs/queue.py), [feed.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/jobs/feed.py), [uploads.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/jobs/uploads.py), [cache.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/jobs/cache.py)

#### Workflow Diagram
```mermaid
flowchart LR
    API["POST /api/v1/jobs or /schedules or /uploads"] -->|"Persisted in SQLite"| Queue["background_jobs / scheduled_jobs"]
    Startup["lifespan(): recover_interrupted()"] -->|"Resets crashed 'running' -> 'pending'"| Queue
    Loop["Background worker loop"] -->|"Bounded by asyncio.Semaphore(max_concurrent_jobs)"| Exec["Execute Handler + Log via RunTracker"]
    Exec -->|"Failure & attempts < max_attempts"| Retry["Re-queue with backoff * 2^(attempts-1)"]
    Exec -->|"Exhausted"| DLQ["status = dead_letter"]
    Exec --> Feed["LiveProgressFeed (pub/sub + history=200)"]
    Uploads["Chunked Upload (offset check + magic-byte safety check)"] --> Feed
    Feed --> Clients["SSE (/api/v1/stream/text), WebSocket (/api/v1/ws/stream), and /api/v1/feed/history"]
```

#### Functionalities, Business Logic & Data Flow
1. **Persistent Priority Job Queue (`JobQueueService`):** Jobs run in priority order (`1` highest to `10`), capped by `asyncio.Semaphore(max_concurrent_jobs)` so background jobs never starve interactive endpoints. Exponential backoff retries move to `dead_letter` after `max_attempts`. Crashed `running` jobs reset cleanly on startup via `recover_interrupted()`.
2. **Timezone-Aware Scheduler (`SchedulerService`):** Evaluates `scheduled_jobs` in IANA `ZoneInfo` and supports catch-up policies when the laptop wakes from sleep: `run_late` (fire once and advance), `drop` (skip missed occurrences), and `merge` (collapse overdue occurrences into one run carrying `merged_count`).
3. **Unified Streaming & Live Feed (`LiveProgressFeed`):** Provides token streaming via SSE (`/api/v1/stream/text`) and WebSocket (`/api/v1/ws/stream`) with disconnect cancellation, plus `/api/v1/feed/history` broadcasting recent job, upload, stream, RAG, and workflow events.
4. **Resumable Safety-Checked Uploads (`UploadService`):** Chunked `init` → `chunk(offset)` → `finalize` flow validates offset contiguity, enforces `WorkspaceBoundary`, blocks executable signatures (`MZ`, `#!`) and mismatched PDF headers, and optionally triggers an `import_document` job.
5. **Mutation-Epoch Cache (`CacheService`):** Tags `/api/v1/briefing` cache entries with TTL + `_data_epoch` (count + max `updated_at` across `notes`, `tasks`, `events`). Any write immediately invalidates stale cache entries automatically.

#### Architectural Decisions (Why / How / When)
- **Why** compute `_data_epoch` inside `CacheService`? Avoids brittle manual cache-clear calls across dozens of repository methods—any table mutation automatically invalidates stale briefings.
- **How** does client cancellation stop streams? SSE inspects `await request.is_disconnected()` per chunk; jobs check `should_continue` step callbacks against `status == "cancelled"`.
- **When** does `SchedulerService.tick()` run? Every 1 second inside the FastAPI `lifespan` worker loop alongside `job_queue.run_pending_once()`.

---

### Milestone 5 — Single LLM Gateway, Model Registry, Fallback & First 4 Assistants
**Files:** [gateway.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/llm/gateway.py), [assistants.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/llm/assistants.py)

#### Workflow Diagram
```mermaid
flowchart TD
    Caller["Assistant / RAG / Workflow"] -->|"messages + model_id?"| GW["LLMGateway.invoke()"]
    GW --> Lookup["ModelRegistryService (llm_models)"]
    Lookup --> Primary["Try primary model (retries up to llm_retry_count)"]
    Primary -->|"Success"| LogOK["Save llm_usage_records + RunTracker(cost) -> GatewayResult"]
    Primary -->|"Error matches llm_fallback_on"| Next["Cascade through llm_fallback_models (e.g. mock:echo-mini)"]
    Next -->|"Success"| LogOK
    Next -->|"All exhausted"| Err503["ExhaustedFallbacksError (503) listing every attempt"]
```

#### Functionalities, Business Logic & Data Flow
1. **Model Catalog & Safe Default Switching (`ModelRegistryService`):** Seeds `anthropic:claude-haiku-5-5` (default, tier 1, `ANTHROPIC_API_KEY`) and `mock:echo-mini` (offline mock, tier 1). Switching default checks enablement + API key availability (`400 model_unavailable` if unusable) and warns when moving to a higher tier or `>= 2.0x` price (`GET /api/v1/llm/providers`, `POST/PUT /api/v1/llm/models`, `PUT /api/v1/llm/default-model`).
2. **Single Gateway (`LLMGateway.invoke`):** Every LLM call goes through LangChain `BaseChatModel` (`ChatAnthropic` or `_LocalMockChatModel` / test mock). Classifies exceptions (`timeout`, `rate_limit`, `auth_error`, `server_error`, `invalid_output`), retries with configurable backoff, cascades through `llm_fallback_models`, computes exact USD token cost, and records every failed + succeeded attempt into `llm_usage_records` (`GET /api/v1/llm/usage`, `GET /api/v1/llm/usage/summary`).
3. **4 LangGraph Assistants (`AssistantOrchestrator`):**
   - `general`: Stateful multi-turn chat backed by `conversations`/`messages`.
   - `personalised`: Extracts preference statements into `memory_facts` and injects saved preferences into system prompts.
   - `calendar`: Exposes `CalendarService` tools and enforces saved constraints (e.g. blocking Friday scheduling if a memory rule forbids it).
   - `task`: Exposes `TaskService`/`NoteService` tools and asks a clarifying question (`needs_clarification=true`) whenever a query matches multiple items instead of guessing.

#### Architectural Decisions (Why / How / When)
- **Why** force every call through one `LLMGateway`? Centralizes API key protection, retry/fallback settings, USD cost accounting, and usage logging so RAG (M6) and Workflows (M7) inherit all protections for free.
- **How** are API keys kept secret? Only the *name* of the env var (`ANTHROPIC_API_KEY`) is saved in `llm_models`; values are read dynamically at runtime and scrubbed via `_scrub_secrets()` before any DB log or `ExhaustedFallbacksError`.
- **When** does fallback fire? Whenever an exception's classified category belongs to `settings.llm_fallback_on` after `llm_retry_count` retries are spent.

---

### Milestone 6 (Prototype) — Boundary-Safe Hybrid RAG & Cited Answers
**Files:** [knowledge.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/rag/knowledge.py), [__init__.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/rag/__init__.py)

#### Workflow Diagram
```mermaid
flowchart LR
    Idx["POST /api/v1/rag/index"] -->|"WorkspaceBoundary.resolve_safe_path()"| Scan["Walk .txt .md .csv .json in data/workspace"]
    Scan --> Hash{"SHA-256 unchanged?"}
    Hash -->|"Yes"| Skip["Skip file (skipped_unchanged)"]
    Hash -->|"No / New"| Chunk["Split ~500-char overlapping chunks + 128-dim signed local vector -> knowledge_chunks"]
    Ask["POST /api/v1/rag/ask"] --> Search["Score = 0.5*keyword + 0.5*cosine (filtered by WorkspaceBoundary)"]
    Search -->|"Max hits < threshold"| Honest["found=false: Cannot find answer (0 hallucinations)"]
    Search -->|"Hits found"| Contra["detect_contradictions() across files + LLMGateway cited synthesis -> answer + sources + contradictions"]
```

#### Functionalities, Business Logic & Data Flow
1. **Incremental Indexing (`KnowledgeService.index_folder`):** Enforces `WorkspaceBoundary` (`403` outside `data/workspace`). Computes SHA-256 per file: skips unchanged files, replaces chunks only for modified files, removes chunks for deleted files, and publishes `"rag"`/`"indexed"` to `LiveProgressFeed`.
2. **Hybrid Local Retrieval (`search`):** Scores every boundary-verified chunk using `0.5 * keyword_score + 0.5 * semantic_score` (signed 128-dim blake2b unigram+trigram cosine similarity—zero external vector DB or embedding API needed).
3. **Contradiction Detection, Citations & Honest Unknown (`ask`):** Filters hits by `score >= 0.18` (and `keyword_score > 0 or semantic_score >= 0.25`). If empty, returns `found: false` with `"I couldn't find an answer to that in the indexed documents."`. Otherwise checks overlapping chunks from different files for conflicting numbers (`detect_contradictions`) and prompts `LLMGateway` to cite `[1]`, `[2]`, and surface both conflicting values.

#### Architectural Decisions (Why / How / When)
- **Why** signed hashed vectors in SQLite JSON instead of Chroma/OpenAI embeddings? Keeps the prototype 100% SQLite-only, zero-dependency, and completely offline while maintaining near-zero false-positive baseline similarity on unrelated queries.
- **How** are M3 security boundaries guaranteed on search? `search()` re-validates every stored `file_path` through `WorkspaceBoundary.resolve_safe_path()` so even manually edited or stale DB rows outside allowed folders never surface.
- **When** are files re-indexed? Only when `POST /api/v1/rag/index` detects a missing path, deleted path, or modified SHA-256 hash.

---

### Milestone 7 (Prototype) — Durable LangGraph Workflows & Controlled Long-Term Memory
**Files:** [prototype.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/workflows/prototype.py), [__init__.py](file:///D:/Projects/Assignment%20Deloitte/src/assistant/workflows/__init__.py)

#### Workflow Diagram
```mermaid
flowchart TD
    Req["POST /api/v1/workflows/meeting-analyze"] --> Extract["Node 1: extract (LLMGateway JSON or deterministic parser)"]
    Extract --> Feed1["LiveProgressFeed ('extract') + Save SQLiteCheckpointSaver"]
    Feed1 --> Critique["Node 2: critique (check summary + action item owners)"]
    Critique -->|"Missing owner/summary and revisions < 1"| Extract
    Critique -->|"Approved or revision cap reached"| Tasks["Node 3: create_tasks via M3 TaskService"]
    Tasks --> Dedupe{"Title already exists in TaskService?"}
    Dedupe -->|"Yes"| Skip["Record in skipped_duplicates"]
    Dedupe -->|"No"| Create["TaskService.create() + hook.created"]
    Create --> Done["Persist final checkpoint -> return thread_id, tasks, summary"]
```

#### Functionalities, Business Logic & Data Flow
1. **Durable SQLite LangGraph Checkpointer (`SQLiteCheckpointSaver`):** Subclasses `BaseCheckpointSaver[str]` and writes serialized LangGraph state checkpoints and task writes directly into `langgraph_checkpoints` & `langgraph_writes` inside `assistant.db`. Calling `GET /api/v1/workflows/runs/{thread_id}` retrieves step-by-step history even after restarting Uvicorn.
2. **Meeting Notes Analyzer (`MeetingAnalyzerService`):**
   - `extract`: Prompts `LLMGateway` for JSON `{summary, speakers, action_items}` (with deterministic transcript line fallback for mock responses).
   - `critique`: Bounded self-checking loop (`revisions < 1`) catches empty summaries or `"Unassigned"` owners and triggers 1 automatic revision before proceeding.
   - `create_tasks`: Lists existing tasks via M3 `TaskService` and skips duplicate titles on re-runs (`skipped_duplicates`) while emitting live progress events to M4 `LiveProgressFeed`.
3. **User-Controlled Long-Term Memory (`MemoryControlService`):** Uses M2 `memory_facts` (`POST /api/v1/memory-facts`, `GET /api/v1/memory-facts/{id}/why`, `DELETE /api/v1/memory-facts/{id}`):
   - Deduplicates identical `(subject, fact_text)` entries cleanly (updating `confidence` and `version`).
   - Stores differing facts on the same `subject` while surfacing explicit `conflicts`.
   - Explains provenance (`"Why do you believe this?"`) with `source`, `confidence`, `version`, and date.
   - Allows permanent forgetting via soft-deletion.

#### Architectural Decisions (Why / How / When)
- **Why** build a minimal `SQLiteCheckpointSaver` directly on `assistant.db`? Avoids extra packages (`langgraph-checkpoint-sqlite` wasn't installed) while proving true restart-durable LangGraph execution inside the single local SQLite DB.
- **How** are infinite self-critique loops prevented? `critique_node` enforces `state["revisions"] < 1` before routing back to `extract`, guaranteeing termination in at most 2 passes.
- **When** are duplicate tasks prevented? Inside `create_tasks_node` every action item's title is compared case-insensitively against active tasks returned by `TaskService.list()`.

---

## 4. Quick Reference: All Implemented Endpoints (`/api/v1`)

| Swagger Group | Endpoints | Milestone |
| :--- | :--- | :--- |
| **1. System** | `GET /health`, `GET /system/info` | M1 + M3 |
| **2. Tasks** | `POST/GET /tasks`, `PATCH/DELETE /tasks/{task_id}` | M2 + M3 |
| **3. Notes & Search** | `POST/GET /notes`, `PATCH/DELETE /notes/{note_id}`, `GET /notes/{id}/history`, `POST /notes/{id}/restore/{ver}`, `GET /search` | M2 + M3 |
| **4. Calendar** | `POST/GET /events`, `PATCH /events/{event_id}` | M2 + M3 |
| **5. Workspace Files** | `GET/POST/DELETE /files`, `GET /files/content` | M3 |
| **6. M4 Jobs, Realtime & Cache** | `GET /stream/text`, `WS /ws/stream`, `GET /feed/history`, `GET /hooks`, `GET /briefing`, `POST/GET /jobs`, `POST /jobs/{id}/cancel`, `POST/GET /schedules`, `POST/GET/PUT /uploads/*` | M4 |
| **7. M5 LLM Gateway** | `GET /llm/providers`, `GET/POST /llm/models`, `PUT /llm/models/{id}`, `PUT /llm/default-model`, `PATCH /llm/settings`, `GET /llm/usage`, `GET /llm/usage/summary` | M5 |
| **8. M5 Assistants** | `POST /assistants/chat`, `GET /conversations/{id}`, `GET /memory-facts` | M5 |
| **9. M6 & M7 Prototype** | `POST /rag/index`, `POST /rag/ask`, `POST /workflows/meeting-analyze`, `GET /workflows/runs/{thread_id}`, `POST /memory-facts`, `GET /memory-facts/{id}/why`, `DELETE /memory-facts/{id}` | M6 + M7 |

---

## 5. Fast Evaluator Oral Q&A Summary

- **Why keep `services/` separate from `api/app.py`?** So HTTP routes (M3), M5 LangGraph assistants, and M7 LangGraph workflows share one deterministic domain contract (`TaskService`, `CalendarService`, `WorkspaceBoundary`) without calling HTTP internally.
- **How does M1–M7 protect privacy & secrets?** Loopback binding (`127.0.0.1`), single `HTTPBearer` token, `WorkspaceBoundary` path confinement, `.env`-only API keys with log/error redaction, and `found: false` abstention in RAG when no local evidence exists.
- **How do concurrent edits, job crashes, and workflow interruptions recover?** Optimistic `version` + 3-way merge (`M2`), `Idempotency-Key` request hashing (`M3`), `recover_interrupted()` + exponential backoff (`M4`), cross-provider `LLMGateway` fallback (`M5`), SHA-256 incremental RAG indexing (`M6`), and `SQLiteCheckpointSaver` on LangGraph (`M7`).
- **How to run and verify everything offline?**
  ```powershell
  .\.venv\Scripts\python.exe -m pytest -v
  .\.venv\Scripts\uvicorn.exe main:app --reload
  ```

---

## 6. Quick Live Evaluation Runbook & Common Pitfalls

1. **Setup `.env` cleanly:** Ensure `ASSISTANT_DATA_DIR=./data` (so `data/workspace`—where [example.txt](file:///D:/Projects/Assignment%20Deloitte/data/workspace/example.txt) lives—is allowed) and `ASSISTANT_LLM_FALLBACK_MODELS=mock:echo-mini` (works offline even if `ANTHROPIC_API_KEY` is blank).
2. **Verify offline tests first:** `.\.venv\Scripts\python.exe -m pytest -v` (`53 passed`) and `.\.venv\Scripts\python.exe -m alembic current` (`0006 (head)`).
3. **JSON Paths in Swagger UI:** Always use `"."` or forward slashes (`"D:/Projects/Assignment Deloitte/data/workspace"`)—single `\` causes JSON `422 Invalid \escape`.
4. **Demo sequence:** Follow [swagger-demo-guide.md](file:///D:/Projects/Assignment%20Deloitte/docs/swagger-demo-guide.md) from section `1` through `9` (`POST /rag/index` → `POST /rag/ask` → `POST /workflows/meeting-analyze` → `GET /workflows/runs/{thread_id}` → `POST /memory-facts` → `GET /memory-facts/{id}/why` → `DELETE /memory-facts/{id}`).
