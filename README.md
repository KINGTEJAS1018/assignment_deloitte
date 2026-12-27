# Local Desktop Assistant (Milestones 1–7 Prototype)

A local-first personal assistant backend built milestone-by-milestone (`SQLite` + `FastAPI` + `LangGraph` + `Anthropic Claude Haiku 5.5` with `mock:echo-mini` offline fallback).

### Current Implementation Status
- **Milestones 1–5 (Complete):** Core config/logging/run tracking (`M1`), async SQLite + Alembic + FTS5 + 3-way merge (`M2`), isolated services + workspace boundary + FastAPI (`M3`), persistent jobs/schedules/SSE/WS/uploads/cache (`M4`), single `LLMGateway` + 4 LangGraph assistants (`M5`).
- **Milestones 6 & 7 (Essential Prototype):** Boundary-confined incremental hybrid RAG Q&A with citations & contradiction warnings (`M6`), plus SQLite-checkpointed LangGraph meeting analyzer (self-critique + idempotent tasks) & controlled long-term memory (`M7`).

---

## How the Project Is Organized (Easy Walkthrough)

| Folder / File | Milestone | Responsibility |
| :--- | :---: | :--- |
| [`main.py`](file:///D:/Projects/Assignment%20Deloitte/main.py) | M1–M7 | Entrypoint for `uvicorn main:app --reload`; runs Alembic migrations (`0001`–`0006`), loads Lumora seed data, and starts the background worker loop. |
| [`src/assistant/config.py`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/config.py), [`logging_setup.py`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/logging_setup.py), [`observability.py`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/observability.py) | **M1** | Config precedence (TOML < `.env` < overrides), runtime-safe reloads, protected OS folder checks, redacted JSON logs, and `runs/runs.jsonl` tracking. |
| [`src/assistant/db/`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/db/__init__.py) + [`alembic/`](file:///D:/Projects/Assignment%20Deloitte/alembic/env.py) | **M2–M7** | Async SQLite (`aiosqlite` + SQLAlchemy 2.0), Alembic revisions (`0001`–`0006`), FTS5 unified search, version history, git-style merge, and TTL retention. |
| [`src/assistant/services/`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/services/__init__.py) | **M3** | Isolated business services: `TaskService`, `NoteService`, `CalendarService` (DST recurrence + clashes), `FileService` (`WorkspaceBoundary`), and `EventHookBus`. |
| [`src/assistant/jobs/`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/jobs/__init__.py) | **M4** | Persistent priority `JobQueueService` (retries + `dead_letter`), DST-safe `SchedulerService` (`run_late`/`drop`/`merge`), `UploadService`, `LiveProgressFeed`, and invalidation-safe `CacheService`. |
| [`src/assistant/llm/`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/llm/__init__.py) | **M5** | Single `LLMGateway` (Anthropic Claude Haiku 5.5 + `mock:echo-mini` fallback, USD cost tracking, secret scrubbing) and 4 LangGraph assistants (`general`, `personalised`, `calendar`, `task`). |
| [`src/assistant/rag/`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/rag/__init__.py) | **M6** | Minimal `KnowledgeService`: SHA-256 incremental workspace indexing (`data/workspace`), hybrid keyword + local vector search, contradiction detection, and cited Q&A. |
| [`src/assistant/workflows/`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/workflows/__init__.py) | **M7** | `SQLiteCheckpointSaver`, durable LangGraph `MeetingAnalyzerService` (extract -> critique -> idempotent tasks), and `MemoryControlService` (dedupe, conflicts, `"why"` provenance, delete). |
| [`src/assistant/api/`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/api/app.py) | **M3–M7** | FastAPI `/api/v1` endpoints organized into 9 numbered Swagger UI sections (`1. System` through `9. M6 & M7 Prototype`). |
| [`tests/`](file:///D:/Projects/Assignment%20Deloitte/tests) | **M1–M7** | 53 offline pytest checks using isolated `tmp_path` SQLite DBs and deterministic mock models. |

---

## 1. Quick Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

Copy `.env.example` to `.env` and adjust as needed (`ASSISTANT_DATA_DIR=./data` points `allowed_workspaces` to `data/workspace`):

```env
ASSISTANT_DATA_DIR=./data
ASSISTANT_API_TOKEN=change-me-local-dev-token
ASSISTANT_LLM_DEFAULT_MODEL=anthropic/claude-haiku-5-5
ASSISTANT_LLM_FALLBACK_MODELS=mock:echo-mini
# Optional for live AICP calls (leaves mock:echo-mini active when blank)
AICP_BASE_URL=https://aicp.us.deloitte.com/v1
AICP_API_KEY=
```

---

## 2. Run & Verify Manually in Swagger UI (`/docs`)

```powershell
.\.venv\Scripts\uvicorn.exe main:app --reload
```

1. Open **`http://127.0.0.1:8000/docs`**.
2. Click **Authorize** (top right) and paste your `ASSISTANT_API_TOKEN` from `.env`.
3. Migrations run automatically up to **`0006 (head)`** and Lumora seed data loads once when empty.
4. Follow the step-by-step copy-paste examples in **[docs/swagger-demo-guide.md](file:///D:/Projects/Assignment%20Deloitte/docs/swagger-demo-guide.md)**.

---

## 3. Run All Offline Tests & Alembic Checks

```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m alembic current
```

Expected: **`53 passed`** and **`0006 (head)`**.

---

## 4. Deeper Documentation

- **[docs/one-stop-milestone-guide.md](file:///D:/Projects/Assignment%20Deloitte/docs/one-stop-milestone-guide.md)** — Complete M1–M7 one-stop reference (Mermaid workflow diagrams per milestone, database ER schema, business rules, data flows, and Why/How/When decisions).
- **[docs/swagger-demo-guide.md](file:///D:/Projects/Assignment%20Deloitte/docs/swagger-demo-guide.md)** — Brief copy-paste Swagger UI showcase for all 9 API sections (`1. System` through `9. M6 & M7 Prototype`).
- **[docs/design-notes.md](file:///D:/Projects/Assignment%20Deloitte/docs/design-notes.md)** — Concise M1–M5 design notes.
- **[docs/gap-log.md](file:///D:/Projects/Assignment%20Deloitte/docs/gap-log.md)** — Ambiguities & documented assumptions (`GAP-01`–`GAP-19`).


M6 now uses persistent local Chroma and SentenceTransformers embeddings. Setup, endpoints, scoring rules and manual acceptance checks: [M6 RAG guide](docs/m6-rag-setup.md). This supersedes the earlier SQLite-only vector prototype description; relational app data remains SQLite.

M7 backend implementation and verification: [M7 guide](docs/m7-backend-guide.md). New migrations: 0007 and 0008.
