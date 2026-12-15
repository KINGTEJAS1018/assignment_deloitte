# Milestone 3 — Design Note: Service Layer & Local API

## Architecture Decisions
1. **Isolated Service Layer (`src/assistant/services/`):**
   - `TaskService`, `NoteService`, `CalendarService`, `FileService`, and `EventHookBus` hold all business logic independent of FastAPI so M5+ agents and HTTP routes share one deterministic contract.
2. **User-Defined Workspace Boundary (`WorkspaceBoundary`):**
   - `allowed_workspaces` defaults to `[]` (deny-all until explicitly configured) and enforces `Path.resolve().is_relative_to(...)` plus symlink checks on every directory listing, read, write, and delete.
3. **Stale-Copy Protection & Idempotency:**
   - Updates require `expected_version` and delegate to M2's 3-way merge (`on_conflict="auto_merge"` or `"raise"`).
   - Writes with `Idempotency-Key` persist request hashes and responses in SQLite `idempotency_records` (Migration `v4`) so retries survive restarts and mismatched payloads return `409`.
4. **Recurring Events, DST & Clash Hints:**
   - `CalendarService.list_occurrences()` expands `daily`/`weekly`/`monthly` rules in the event's IANA `ZoneInfo` (`datetime.combine` on local date + wall-clock time) so DST transitions preserve local meeting times, while honoring `exdates` and per-date `overrides` and returning overlapping `clash_hints`.
5. **Local HTTP API, Guards & Observability (`src/assistant/api/app.py`):**
   - `/api/v1/*` routes enforce constant-time Bearer token auth, sliding-window rate limits (`429`), request size limits (`413`), uniform scrubbed error payloads, and `X-Request-ID` correlation into M1 `ObservabilitySystem`.

## Deviations / Notes
- Implemented lightweight `ContextVar`-based `X-Request-ID` correlation directly in FastAPI middleware instead of requiring an external `asgi-correlation-id` install, keeping the local environment zero-extra-dependency while preserving the exact `X-Request-ID` → `run_id` contract.
