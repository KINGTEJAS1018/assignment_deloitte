# Local Desktop Assistant (Milestones 1–3)

A clean, local-first Python backend built milestone-by-milestone following the assignment brief:
- **M1:** Settings precedence, atomic runtime reload, protected OS folder guard, redacted JSON logs, and local run observability (`runs.jsonl`).
- **M2:** Async SQLite (`aiosqlite` + SQLAlchemy 2.0), **Alembic** migrations, unified **FTS5** search, change history & restore, git-style concurrent merge, soft deletion, and TTL retention rules.
- **M3:** Isolated service layer, user-defined workspace file boundary, FastAPI `/api/v1` API with Swagger UI **Authorize 🔒**, idempotency keys, DST-safe recurring events + clash hints, rate/size limits, and event hooks.
- **M4:** Non-blocking concurrency (`max_concurrent_jobs`), SSE & WebSocket streaming with client cancellation, SQLite persistent priority job queue (exponential backoff + `dead_letter`), missed-job scheduler (`run_late`/`drop`/`merge`), resumable safety-checked uploads, unified live progress feed, and invalidation-safe caching.

---

## 1. Quick Setup (Fresh Machine)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

Optional: copy `.env.example` to `.env` to customize `ASSISTANT_API_TOKEN` or `ASSISTANT_DATA_DIR`.

---

## 2. Run the Server & Test Manually in Swagger UI (`/docs`)

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --reload
```

1. Open **`http://127.0.0.1:8000/docs`**.
2. Click **Authorize 🔒** (top right) and paste your token (`change-me-local-dev-token` by default, or your `.env` `ASSISTANT_API_TOKEN` — **without** typing `Bearer`).
3. The database (`data/assistant.db`) is automatically migrated via **Alembic** and pre-loaded with synthetic Lumora Systems sample data (`seed-note-alpha-charter`, `seed-task-orion-signoff`, `seed-event-beacon-handover`).

---

## 3. Alembic Database Migrations

```powershell
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic history
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic downgrade -1
```

---

## 4. Run Automated Offline Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
All tests run offline against isolated `tmp_path` directories and never touch real user data or make network calls.

---

## 5. Complete Architecture & Component Reference

For a detailed **What / Why / How** guide covering every file and function implemented in Milestones 1–3 plus the planned architecture for Milestones 4–10, see [docs/architecture-and-reference.md](file:///D:/Projects/Assignment%20Deloitte/docs/architecture-and-reference.md).
