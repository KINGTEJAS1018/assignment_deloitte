# M3 — Service Layer & Local API Plan

## Goal
Expose **calendar, tasks, notes, and workspace-confined files** through an isolated async service layer (`src/assistant/services/`) and a local FastAPI HTTP API (`src/assistant/api/`, `main.py`) with browser-tryable Swagger UI (`/docs`) so an evaluator can test all features end-to-end.

## Risks & Mitigations
1. **Path traversal & symlink escapes:** Normalize and resolve paths in `WorkspaceBoundary`, requiring `resolved.is_relative_to(root)` for user-configured `allowed_workspaces` (default `()` = deny all file access).
2. **Retried requests executing twice:** Persist `Idempotency-Key` request hashes and responses in SQLite `idempotency_records`; replay exact responses or return `409` on payload mismatch.
3. **DST clock shifts on recurring events:** Expand `daily`/`weekly`/`monthly` recurrences in the event's IANA `ZoneInfo` (`datetime.combine(local_date, wall_time, tz)`), applying `exdates` and per-date `overrides`.
4. **Accidental LAN/Wi-Fi exposure or leaked errors:** Bind `127.0.0.1` by default, enforce `HTTPBearer` token auth (enabling Swagger UI **Authorize 🔒**), and map errors to safe JSON without tracebacks or secrets.
5. **Request floods & oversized payloads:** Enforce sliding-window `rate_limit_per_minute` (`429`) and `max_request_bytes` (`413`).

## API & Versioning Decisions
- Routes live under `/api/v1/...` with `X-API-Version: v1` and documented `Deprecation` / `Sunset` headers for future version phase-outs.
- `X-Request-ID` flows into M1 `RunTracker.track(run_id=...)` so every HTTP call produces an observability record.
- `EventHookBus` notifies registered local callbacks on `task.*` and `event.*` changes and records deliveries in `hook_deliveries` (`GET /api/v1/hooks`).
- Evaluator helper endpoints in `/docs`: `/api/v1/system/info`, `/api/v1/notes/{id}/history`, `/api/v1/notes/{id}/restore/{version}`, `/api/v1/retention/preview`, and `/api/v1/search`.

## Definition of Done
- `uvicorn main:app --reload` starts cleanly, initializes Alembic DB + seed data, and exposes interactive `/docs` with **Authorize 🔒**.
- Offline `TestClient` suite verifies auth, workspace boundaries, idempotency, stale-version conflicts, recurring DST events + clash hints, rate/size limits, hooks, and request observability.
