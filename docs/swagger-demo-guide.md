# Swagger UI Manual Showcase & Endpoint Demo Guide

A brief, copy-pasteable walkthrough to demonstrate **every Swagger UI group (`1`–`9`)** at `http://127.0.0.1:8000/docs`.

---

## 0. Start & Authorize (30 Seconds)

1. Start Uvicorn from `D:\Projects\Assignment Deloitte`:
   ```powershell
   .\.venv\Scripts\uvicorn.exe main:app --reload
   ```
2. Open **`http://127.0.0.1:8000/docs`**.
3. Click **Authorize** (top right) and paste your `ASSISTANT_API_TOKEN` from `.env`.
4. *(Good to know)*:
   - Use `"."` or forward slashes (`"D:/..."`) for Windows paths in JSON—single `\` fails JSON validation (`422`).
   - All LLM endpoints use `anthropic:claude-haiku-5-5` when `ANTHROPIC_API_KEY` is set, and fall back to `mock:echo-mini` when blank.

---

## 1. System (`1. System`)

| Endpoint | How to Test | Expected Result |
| :--- | :--- | :--- |
| `GET /api/v1/health` | Click **Execute** (works without auth) | `{"status": "ok", "api_version": "v1"}` |
| `GET /api/v1/system/info` | Click **Execute** (with auth) | Shows `"alembic_revision": "0006"`, `allowed_workspaces`, `llm_default_model`, and `recent_runs` |

---

## 2. Tasks (`2. Tasks`)

1. **`POST /api/v1/tasks`** — Header `Idempotency-Key: demo-task-1`:
   ```json
   {
     "title": "Approve Helio Foods forecast",
     "description": "Verify March 2026 Beacon pilot demand numbers",
     "status": "open",
     "priority": 1
   }
   ```
   - Call **twice** with the same `Idempotency-Key` → returns the cached `201` record (no duplicate). Change `title` with the **same** key → `409 Conflict`.
2. **`GET /api/v1/tasks`** → Lists seeded Lumora tasks + your new task (copy `id` & `version`).
3. **`PATCH /api/v1/tasks/{task_id}`**:
   ```json
   { "expected_version": 1, "status": "completed" }
   ```
4. **`DELETE /api/v1/tasks/{task_id}`** → Soft-deletes the task (`deleted_at` set).

---

## 3. Notes, Versioning, Merge & Search (`3. Notes & Search`)

1. **`POST /api/v1/notes`**:
   ```json
   {
     "title": "Alpha Cutover Review",
     "content": "Orion warehouse cutover checklist confirmed at 09:30 IST.",
     "tags": ["alpha", "orion"]
   }
   ```
   Copy the returned note `id`.
2. **`GET /api/v1/notes`** → Lists active notes.
3. **`PATCH /api/v1/notes/{note_id}`** (run with `expected_version: 1` twice!):
   - 1st call (`"content": "Line A"`): cleanly updates to `version: 2`.
   - 2nd call keeping `expected_version: 1` (`"content": "Line B"`): triggers 3-way merge (`had_conflict: true` with git conflict markers).
4. **`GET /api/v1/notes/{note_id}/history`** → Shows every version snapshot (`1`, `2`, `3`).
5. **`POST /api/v1/notes/{note_id}/restore/1`** → Restores v1 as new `version: 4`.
6. **`GET /api/v1/search?q=Orion`** → FTS5 full-text search across notes, tasks, and chat messages.
7. **`DELETE /api/v1/notes/{note_id}`** → Soft-deletes note and removes it from `GET /api/v1/search`.

---

## 4. Calendar (`4. Calendar`)

1. **`POST /api/v1/events`**:
   ```json
   {
     "title": "Beacon Weekly Sync",
     "description": "Cross-timezone review",
     "timezone": "Asia/Kolkata",
     "start_at": "2026-03-04T23:00:00+05:30",
     "end_at": "2026-03-05T00:00:00+05:30",
     "recurrence": { "freq": "weekly", "interval": 1, "count": 3 },
     "exdates": ["2026-03-11"]
   }
   ```
   - Call twice with slightly overlapping time → second call reports `"clash_hints"`.
2. **`GET /api/v1/events`** → Expands recurring occurrences (skips `2026-03-11` exdate).
3. **`PATCH /api/v1/events/{event_id}`**:
   ```json
   { "expected_version": 1, "title": "Beacon Sync (Rescheduled)", "on_conflict": "auto_merge" }
   ```

---

## 5. Workspace Files (`5. Workspace Files`)

1. **`POST /api/v1/files`**:
   ```json
   { "path": "notes/evaluator-check.txt", "content": "Safe workspace file write" }
   ```
2. **`GET /api/v1/files`** (`path = .`) → Lists `data/workspace` (`example.txt`, `notes/`, etc.).
3. **`GET /api/v1/files/content`**:
   - `path = notes/evaluator-check.txt` → returns file content (`200`).
   - `path = C:/Windows/win.ini` → **`403 access_denied`** (proves `WorkspaceBoundary`).
4. **`DELETE /api/v1/files`** (`path = notes/evaluator-check.txt`) → Deletes the test file.

---

## 6. M4 Jobs, Realtime & Cache (`6. M4 Jobs, Realtime & Cache`)

1. **`GET /api/v1/briefing`** → Click Execute twice: 1st returns `"cached": false`, 2nd returns `"cached": true`. Create a task in Section 2, then call `/briefing` again → automatically becomes `"cached": false` (epoch invalidation).
2. **`POST /api/v1/jobs`**:
   ```json
   {
     "job_type": "import_document",
     "payload": { "path": "notes/demo.txt", "steps": 6, "step_delay": 0.3 },
     "priority": 1
   }
   ```
   Check **`GET /api/v1/jobs`** (and optionally **`POST /api/v1/jobs/{job_id}/cancel`**).
3. **`POST /api/v1/schedules`** (uses prefilled example) → **`GET /api/v1/schedules`**.
4. **`GET /api/v1/stream/text`** → Streams SSE chunks live; **`GET /api/v1/feed/history`** → Shows job/stream/RAG/workflow progress events; **`GET /api/v1/hooks`** → Shows `task.created` / `event.created` deliveries.
5. **Resumable Upload:** `POST /api/v1/uploads/init` (`total_bytes: 12`) → `PUT /api/v1/uploads/{upload_id}/chunk?offset=0&text=Hello%20World!` → `GET /api/v1/uploads/{upload_id}` → `POST /api/v1/uploads/{upload_id}/finalize`.

---

## 7. M5 LLM Gateway (`7. M5 LLM Gateway`)

1. **`GET /api/v1/llm/providers`** & **`GET /api/v1/llm/models`** → Lists `anthropic:claude-haiku-5-5` + `mock:echo-mini`, key availability, and prices.
2. **`POST /api/v1/llm/models`** & **`PUT /api/v1/llm/models/{model_id}`** → Add/update pricing or `is_enabled`.
3. **`PUT /api/v1/llm/default-model`** → Switch default (returns `400` if key missing/disabled; warns if higher tier/`>= 2x` price).
4. **`PATCH /api/v1/llm/settings`** → Adjust `llm_retry_count` & `llm_fallback_models`.
5. **`GET /api/v1/llm/usage`** & **`GET /api/v1/llm/usage/summary`** → Shows every attempt, token counts, and total USD cost.

---

## 8. M5 Assistants (`8. M5 Assistants`)

1. **`POST /api/v1/assistants/chat`** (try `personalised`, then `general` with returned `conversation_id`):
   ```json
   {
     "assistant": "personalised",
     "message": "Remember my name is Diego and keep answers short."
   }
   ```
2. **`GET /api/v1/conversations/{conversation_id}`** → Shows persisted chat turns.
3. **`GET /api/v1/memory-facts`** → Shows saved preferences (`Diego`).

---

## 9. M6 & M7 Prototype (`9. M6 & M7 Prototype`)

### M6 RAG (over `data/workspace/example.txt`)
1. **`POST /api/v1/rag/index`**:
   - `{"folder": "."}` twice → 1st indexes `example.txt`, 2nd shows `"skipped_unchanged": 1`.
   - `{"folder": "C:/Windows"}` → `403 access_denied`.
2. **`POST /api/v1/rag/ask`**:
   - Answered from `example.txt`: `{"question": "How is aqua_regia made?", "top_k": 4}` → `"found": true` + hybrid scores & sources.
   - Contradiction check (optional): create two files via `POST /api/v1/files` (`cap_v1.md`: `"cap is 45,000"`, `cap_v2.md`: `"cap is 60,000"`), re-index `{"folder": "."}`, ask `"What is the cap?"` → `"contradictions"` surfaces both files.
   - Honest unknown: `{"question": "What is the orbital velocity of Neptune?", "top_k": 4}` → `"found": false`, `"sources": []`.

### M7 Durable LangGraph Workflow & Memory
3. **`POST /api/v1/workflows/meeting-analyze`**:
   ```json
   {
     "thread_id": "demo-meeting-1",
     "transcript": "Meera: Finalize lab.\nRaj: Action: Prepare nitric acid safety sheet.\nMeera: Action: Review aqua_regia checklist."
   }
   ```
   - Check **`GET /api/v1/tasks`** → tasks created.
   - Re-run with `"thread_id": "demo-meeting-2"` & same transcript → `"created_tasks": []`, `"skipped_duplicates"` lists both titles.
4. **`GET /api/v1/workflows/runs/demo-meeting-1`** → Shows persisted LangGraph checkpoints (survives stopping/restarting Uvicorn).
5. **`POST /api/v1/memory-facts`** → Save `{ "subject": "lab_rule", "fact_text": "Never skip fume hood check.", "source": "safety_meeting", "confidence": 0.95 }` → re-send same body (`"deduplicated"`) → send differing `fact_text` on `"lab_rule"` (`"stored_with_conflict"`).
6. **`GET /api/v1/memory-facts/{fact_id}/why`** → Returns source, confidence, version & explanation.
7. **`DELETE /api/v1/memory-facts/{fact_id}`** → Removes fact (`404` on subsequent `/why`).
