# Milestone 3 — Before You Code Plan: Service Layer & Local API

## 1. Objective
Expose the assistant's core capabilities (**calendar, tasks, notes, and files**) through an isolated, transport-agnostic service layer (`src/assistant/services/`) and a local-only FastAPI HTTP API (`src/assistant/api/`) with strict workspace access boundaries, single-token auth, idempotency, recurring events with exceptions, rate/size limits, event hooks, and M1 observability correlation.

## 2. Risks Identified
1. **Path traversal & symlink escapes:** File APIs could be tricked via `../` or symlinks into reading/writing outside user-approved workspace directories (e.g. `C:\Windows` or `.env`).
2. **Duplicate writes on client retries:** Network/client restarts retrying `POST` or `PUT` requests could create duplicate tasks, events, or notes.
3. **DST & timezone drift in recurring events:** Adding fixed `timedelta(days=7)` in UTC shifts local wall-clock meeting times across Daylight Saving Time transitions.
4. **Local Wi-Fi exposure & secret leakage:** Binding to `0.0.0.0` or returning raw exceptions could expose the local assistant or tokens to the network.
5. **Transport-coupled business logic:** Putting validation, hooks, or conflict rules inside FastAPI routes would force M5+ agents to duplicate logic.

## 3. Assumptions
- FastAPI binds to `127.0.0.1` by default and requires `Authorization: Bearer <api_token>` (except `/api/v1/health`).
- File operations are strictly confined to `Settings.allowed_workspaces` (resolved via `Path.resolve().is_relative_to(...)`); if no workspace is configured, all file operations are denied by default.
- Recurring events store `rrule` (`freq`: `daily`|`weekly`|`monthly`, `interval`, `count`/`until`), `exdates` (ISO dates/datetimes to skip), and `overrides` (per-occurrence reschedules), expanded in the event's IANA `ZoneInfo` so local wall-clock time stays consistent across DST changes.
- Idempotency keys (`Idempotency-Key` header) are persisted in SQLite (`idempotency_records`) so replays survive restarts; reusing a key with a different payload hash returns `409 Conflict`.
- `asgi-correlation-id` bridges `X-Request-ID` directly into M1 `ObservabilitySystem.start_run(run_id=...)` when installed, with a clean UUID fallback if absent.

## 4. Brief Ambiguities & Gaps (see `docs/gap-log.md`)
- **API versioning & deprecation:** `/api/v1/...` prefix with `X-API-Version: v1` and documented `Deprecation` / `Sunset` header policy for future `v2` transitions.
- **Event hooks:** In-process `EventHookBus` + SQLite `hook_deliveries` log so local scripts/callbacks receive `task.*` / `event.*` notifications and users can inspect what was sent.

## 5. Definition of Done
- Service layer (`CalendarService`, `TaskService`, `NoteService`, `FileService`, `EventHookBus`) works identically with or without HTTP.
- FastAPI `/docs` and `/api/v1/*` routes enforce Bearer auth, rate limits (`429`), size limits (`413`), safe JSON errors, idempotency, stale-version protection, and workspace boundaries (`403`).
- Recurring events + exceptions + DST expansion + clash hints work accurately.
- Every API request writes a correlated run in M1 `ObservabilitySystem`.
- Offline `TestClient` suite (`tests/m03/`) and `scripts/demo_m03.py` pass with zero network calls.
