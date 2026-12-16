# M4 — Concurrent Work, Streaming & Background Jobs Plan

## Goal
Keep the assistant responsive during slow or long-running work by adding bit-by-bit streaming with cancellation, a SQLite-backed priority job queue with exponential backoff retries, concurrency limits, missed-job schedule policies, resumable safety-checked uploads, a unified live progress feed, and invalidation-safe caching.

## Risks & Mitigations
1. **Background bursts starving interactive HTTP requests:** Enforce `asyncio.Semaphore(max_concurrent_jobs)` (runtime-mutable via M1 `SettingsManager`) and keep all DB/file work async or bounded.
2. **Stalled/crashed jobs lost on restart:** Store jobs and schedules in SQLite (`background_jobs`, `scheduled_jobs`); recover `running` jobs back to `pending` on startup.
3. **Poison jobs retrying forever:** Cap retries with `max_attempts`, double wait times (`backoff_seconds * 2**(attempt-1)`), and transition exhausted jobs to `dead_letter` while recording every attempt in M1 `RunTracker`.
4. **Spoofed or oversized uploads:** Enforce `max_upload_bytes`, validate relative target paths through M3 `WorkspaceBoundary`, reject executable binary headers (`MZ`, `\x7fELF`), and verify `.pdf` (`%PDF-`) / UTF-8 text claims.
5. **Missed schedules across laptop sleep / DST / timezone travel:** Evaluate repeating schedules in local `ZoneInfo` (`datetime.combine`) and apply per-schedule `missed_policy` (`run_late`, `drop`, `merge`).
6. **Stale cached results:** Tag every `response_cache` entry with an invalidation epoch (`data_version`) that increments on task/note/event writes so stale briefings are never served.

## Brief Ambiguities & Gaps (see `docs/gap-log.md`)
- `dead_letter` policy for repeatedly failing jobs (`GAP-12`).
- Missed-job semantics for `run_late`, `drop`, and `merge` (`GAP-13`).
- Resumable upload safety verification rules (`GAP-14`).
- Cache invalidation contract (`GAP-15`).

## Definition of Done
- Slow jobs never block `/api/v1/health` or `/api/v1/tasks`.
- Streaming (SSE + WebSocket) emits chunks progressively and stops cleanly when cancelled/disconnected.
- SQLite job queue survives restarts, respects priorities, retries with exponential backoff, moves exhausted jobs to `dead_letter`, and logs runs to M1 `RunTracker`.
- `max_concurrent_jobs` limits concurrent workers cleanly.
- One-off and repeating schedules (reminders, daily briefing) handle timezones, DST, and `run_late`/`drop`/`merge` catch-up.
- Resumable uploads survive mid-upload interruption, reject spoofed/unsafe files, and support cancellable long imports.
- Unified live progress feed broadcasts multi-task events; briefing cache invalidates on data mutation.
- Offline `pytest` suite (`tests/integration/test_m4_jobs_and_streaming.py`) verifies every deliverable.
