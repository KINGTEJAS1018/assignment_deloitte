# M7 backend: assistants, runs and memory

See [the code verification checklist](m7-verification-checklist.md) for current evidence and operating limits.

## Status and requirement coverage

M1-M6 and AICP are pushed. M7 implementation is local and uses existing dependencies. Application startup applies Alembic migrations 0007 (draft artifacts) and 0008 (run metadata and memory events).

- [x] Meeting transcript input, including selection from an approved workspace path.
- [x] Persisted transcript, summary, speakers, action items and linked tasks.
- [x] Meeting trends: original meeting count, speaker participation and actions per owner. Replays do not inflate counts.
- [x] Email and presentation draft generation through the configured LLM gateway, structured fields, persistence, listing and HTML download.
- [x] Escaped artifact HTML, restricted content policy and authenticated downloads. No email sending endpoint.
- [x] Persisted run status, parent run, source checkpoint, attempts and elapsed time.
- [x] Resume failed/interrupted runs using saved LangGraph state.
- [x] Replay as a new run, branch from a checkpoint, and compare results without overwriting the original run.
- [x] Memory search, version-checked edits, provenance and creation/merge/edit/conflict/forget history.
- [x] Automated crash-after-task-save test confirms recovery links existing tasks and avoids duplicates.
- [ ] Frontend transcript selection screens, sandboxed preview frame, run timeline/parallel lanes, comparison screen and memory controls. These remain frontend work.

## API walkthrough

Start with `python -m uvicorn main:app --host 127.0.0.1 --port 8000`, open `/docs`, and authorize using ASSISTANT_API_TOKEN. Use the existing AICP settings for live model calls.

1. `POST /api/v1/workflows/meeting-analyze` with `{"transcript":"Alice: Action: Send budget","model_id":"anthropic/claude-haiku-5-5"}`. Alternatively provide `transcript_path` pointing to a UTF-8 file within an approved workspace. Exactly one input is required.
2. `GET /api/v1/meetings` lists persisted meetings/runs; `GET /api/v1/meetings/{run_id}` returns transcript, result, lineage, status and attempts. `GET /api/v1/meetings/trends` returns aggregates.
3. `GET /api/v1/workflows/runs/{run_id}` returns checkpoint history with timestamps. After a failure, `POST /api/v1/workflows/runs/{run_id}/resume` continues saved work. Resuming an already completed run returns its saved result.
4. `POST /api/v1/workflows/runs/{run_id}/replay` with `{}` repeats the analysis in a new run. Supply a changed `transcript` or `model_id` to compare alternatives.
5. `POST /api/v1/workflows/runs/{run_id}/branch` requires `checkpoint_id` from that run's history. Unchanged input continues from that snapshot. Changed transcript/model restarts extraction in the child run and retains the source checkpoint reference.
6. `GET /api/v1/workflows/compare?left=RUN_A&right=RUN_B` returns both run records and changed result fields for comparison.
7. `POST /api/v1/drafts/email` or `/api/v1/drafts/presentation` with `{"brief":"Prepare the quarterly review","model_id":"anthropic/claude-haiku-5-5"}` creates a saved draft. Email has subject/body; presentation has title/slides/bullets.
8. `GET /api/v1/drafts` lists artifacts; `GET /api/v1/drafts/{id}` reopens one; `GET /api/v1/drafts/{id}/download` downloads HTML with restrictive headers. The future UI must use a sandboxed iframe for preview.
9. Search using `GET /api/v1/memory-facts/search?q=budget`. Edit using `PATCH /api/v1/memory-facts/{id}` with `{"expected_version":1,"fact_text":"Updated preference"}`. Stale edits return 409. Read `/why` for current provenance and `/history` for changes. DELETE forgets the fact from active memory.

## Verification and limits

The M7 integration scenarios cover crash after a task was committed, new-app resume, completed-run resume, unchanged branching, changed replay, comparison, trends, transcript folder rejection, draft persistence and HTML escaping, memory edits/conflicts and forgetting after reload.

Use a single application worker for meeting execution. The coordinator serializes meeting task effects within that process. Task reuse currently matches normalized titles across active tasks; inspect linked_tasks to distinguish reused tasks from newly created tasks. Existing prototype checkpoint history remains readable; managed run records start with the new implementation.

Memory forgetting is soft deletion: history is retained for user inspection. Permanent erasure belongs to M8. Invalid live-model draft structures return 502 rather than a broken artifact. Mock-only drafts have a plain-text fallback for offline tests. Frontend preview isolation and real-model content quality cannot be established by these backend tests.

## Shared memory write rules

Assistant saves, memory API calls and repository inserts use `services/memory.py`. Inputs collapse whitespace; duplicate matching also ignores case. Repeated saves merge into the active fact, preserve earlier provenance in history, keep the higher confidence and increment the version. An edit requires the current version and rejects an existing duplicate with HTTP 409 and `duplicate_id`. Different text under the same subject is reported and journaled as a potential conflict; this is a heuristic, not semantic contradiction detection.

Each save, edit and forget reserves the SQLite writer before reading (`BEGIN IMMEDIATE`). Fact changes and history commit in the same transaction. A rejected edit or history failure rolls back all changes. No-op edits preserve the version and history. Deleted facts stay out of duplicate matching and cannot be edited; history remains available. Existing historical duplicates are not silently rewritten.

To review manually: save the same preference through chat twice with different casing/spacing, inspect one active fact and its `/history`, then attempt an edit matching another fact and expect 409. Edit to different text under the same subject and inspect the returned `conflicts` and history. Reload before retrying a stale version.
