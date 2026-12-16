# Local Desktop Assistant (Milestones 1–5)

A local-first personal assistant backend built strictly milestone-by-milestone (`SQLite` + `FastAPI` + `LangGraph` + `Anthropic Claude`).

---

## How the Project Is Organized (Easy Walkthrough)

| Folder / File | Milestone | Responsibility |
| :--- | :---: | :--- |
| [`main.py`](file:///D:/Projects/Assignment%20Deloitte/main.py) | M1–M5 | Entrypoint for `uvicorn main:app --reload`; runs Alembic migrations, loads seed data, and starts the background worker loop. |
| [`src/assistant/config.py`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/config.py), [`logging_setup.py`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/logging_setup.py), [`observability.py`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/observability.py) | **M1** | Config precedence (TOML < `.env` < overrides), runtime-safe reloads, protected OS folder checks, redacted JSON logs, and `runs/runs.jsonl` tracking. |
| [`src/assistant/db/`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/db/__init__.py) + [`alembic/`](file:///D:/Projects/Assignment%20Deloitte/alembic/env.py) | **M2** | Async SQLite (`aiosqlite` + SQLAlchemy 2.0), Alembic revisions (`0001`–`0005`), FTS5 unified search, version history, git-style merge, and TTL retention. |
| [`src/assistant/services/`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/services/__init__.py) | **M3** | Isolated business services: `TaskService`, `NoteService`, `CalendarService` (DST recurrence + clashes), `FileService` (workspace sandbox), and `EventHookBus`. |
| [`src/assistant/jobs/`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/jobs/__init__.py) | **M4** | Persistent priority `JobQueueService` (retries + `dead_letter`), DST-safe `SchedulerService` (`run_late`/`drop`/`merge`), `UploadService` (resumable + safety checks), `LiveProgressFeed`, and invalidation-safe `CacheService`. |
| [`src/assistant/llm/`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/llm/__init__.py) | **M5** | Single `LLMGateway` (Anthropic + OpenAI fallback + offline `mock`, USD cost tracking, secret scrubbing) and 4 LangGraph assistants (`general`, `personalised`, `calendar`, `task`). |
| [`src/assistant/api/`](file:///D:/Projects/Assignment%20Deloitte/src/assistant/api/app.py) | **M3–M5** | FastAPI `/api/v1` endpoints organized cleanly into 11 numbered Swagger sections with Bearer auth, `Idempotency-Key`, rate limits (`429`), SSE, and WebSocket streaming. |
| [`tests/`](file:///D:/Projects/Assignment%20Deloitte/tests) | **M1–M5** | 100% offline pytest suite using isolated `tmp_path` SQLite DBs and zero live network/LLM calls. |

---

## 1. Quick Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

Open `.env` (or copy `.env.example` to `.env`) and set your Anthropic API key:

```env
ASSISTANT_API_TOKEN=TejasKamble
ASSISTANT_LLM_DEFAULT_MODEL=anthropic:claude-3-5-haiku
ASSISTANT_LLM_FALLBACK_MODELS=anthropic:claude-sonnet-4-20250514
ANTHROPIC_API_KEY=sk-ant-...
```

---

## 2. Run & Verify Manually in Swagger UI (`/docs`)

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --reload
```

1. Open **`http://127.0.0.1:8000/docs`**.
2. Click **Authorize 🔒** and enter your `ASSISTANT_API_TOKEN` (`TejasKamble` from `.env`).
3. Database migrations run automatically up to **`0005 (head)`** and sample Lumora Systems records load once when empty.
4. Test **`10. M5 LLM Gateway & Usage`** and **`11. M5 Assistants & Chats`** (`POST /api/v1/assistants/chat`). *(For offline demos without spending credits, pass `"model_id": "mock:echo-mini"`.)*

---

## 3. Run All Offline Tests & Alembic Checks

```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m alembic current
```

---

## 4. Deeper Documentation

- [docs/design-notes.md](file:///D:/Projects/Assignment%20Deloitte/docs/design-notes.md) — Concise M1–M5 design decisions & schema overview.
- [docs/gap-log.md](file:///D:/Projects/Assignment%20Deloitte/docs/gap-log.md) — Ambiguities & documented assumptions (`GAP-01`–`GAP-19`).
- [docs/architecture-and-reference.md](file:///D:/Projects/Assignment%20Deloitte/docs/architecture-and-reference.md) — Detailed M1–M3 walkthrough + M4–M10 roadmap.
