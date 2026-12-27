# Local Desktop Assistant — Complete Backend (Milestones 1–10)

A local-first personal assistant backend built milestone-by-milestone (`SQLite` + `FastAPI` + `LangGraph` + `Chroma` + `SentenceTransformers` + optional AICP/Anthropic LLM with `mock:echo-mini` offline fallback).

### Current Implementation Status
- **Milestones 1–10 Backend (Complete):**
  - **M1:** Config precedence, protected OS folder checks, redacted JSON logs, run tracking, settings API.
  - **M2:** Async SQLite + Alembic (`0001`–`0012`), FTS5 search, version history, 3-way merge, soft-delete + restore (notes & tasks), idempotency.
  - **M3:** Calendar with DST recurrence, `edit_scope`, clashes, natural-language date parser (`/api/v1/calendar/parse-date`), and allowed-workspace file boundary.
  - **M4:** Persistent priority jobs queue, schedules, SSE/WebSocket streaming, resumable uploads, progress feed, daily briefing cache.
  - **M5:** Single `LLMGateway`, provider/model pricing registry, retries/fallbacks, cost tracking, 4 LangGraph assistants (`general`, `personalised`, `calendar`, `task`).
  - **M6:** Incremental workspace RAG with Chroma + SentenceTransformers, cited answers with offsets/matches, contradiction hints, quality evaluation.
  - **M7:** Durable SQLite-checkpointed meeting analyzer, trends, resume/replay/branch/compare, escaped HTML email/presentation drafts, controlled memory with provenance & conflicts.
  - **M8:** Policy rules CRUD + pre-check, 15-min approvals, persistent dry-run mode, SHA-256 hash-chained audit log + verify, PII redaction scan/view/reveal, alerts, export & token-confirmed erase.
  - **M9:** Single-entry router (`none_fits` + feedback), custom assistants & plug-ins with permissions, workflow builder (6 step types, step-level validation, versions/compare/restore, simulate, triggers, run history, automatic undo/compensation on failure).
  - **M10:** Privacy-safe run lookup by ID, usage/cost report with honest 30-day forecast, "what if budget is X" simulator, prompt-version quality comparison (real vs. noise), opt-in crash reports (off by default + payload preview), and automatic static SPA serving from `frontend/dist` when built.

---

## Quick Setup (New Machine)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Copy-Item .env.example .env
```

Key `.env` variables:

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

## One Command to Start Everything

```powershell
.\.venv\Scripts\uvicorn.exe main:app --host 127.0.0.1 --port 8000
```

- **Swagger UI:** `http://127.0.0.1:8000/docs` (click **Authorize** and paste `ASSISTANT_API_TOKEN`).
- Migrations run automatically up to **`0012 (head)`** and Lumora seed data loads once when empty.
- Once the React frontend is built into `frontend/dist`, the backend serves it automatically at `http://127.0.0.1:8000/`.

---

## Run Offline Tests & Alembic Check

```powershell
.\.venv\Scripts\python.exe -m pytest -q -k "not test_m6_rag_incremental_boundary_citations_contradictions_and_unknown"
.\.venv\Scripts\python.exe -m alembic current
```

Expected Alembic revision: **`0012 (head)`**.
*(Note: `test_m6_rag_incremental_boundary_citations_contradictions_and_unknown` downloads `sentence-transformers/all-MiniLM-L6-v2` on first run and needs internet access or a pre-cached model.)*
