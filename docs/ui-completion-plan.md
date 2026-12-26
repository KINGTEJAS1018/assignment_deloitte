# Local Desktop Assistant UI completion checklist

The December disconnect PDF describes a local React app for a person who never opens a terminal. The existing Python service is the starting point. Its milestone numbers describe backend work. Use the **UI milestones below** to track submission progress. PDF page numbers refer to the attached file, whose introduction is on page 18.

## Baseline and first steps

- [x] Located the Python entry point, six Alembic revisions, SQLite seed loader, FastAPI routes and backend tests. These checks establish that implementation exists, not that every scenario passes.
- [ ] **0 of 10 UI milestones verified.** No React project, package manifest, browser tests or built UI found in this checkout. If a separate frontend exists, bring it into the review before scaffolding.
- [ ] Locate the supplied designs, SVGs, tokens, study material and seed guide mentioned on pp. 15–18. They were absent from tracked files. Compare the Lumora seed with the guide. Record provisional design choices while waiting for assets.
- [ ] Run the backend from the repository root using the existing environment. For a clean install follow the [README](../README.md). Keep the local token outside version control.

```powershell
.\.venv\Scripts\python.exe -m pytest -vv --basetemp ".pytest_cache\ui-$([guid]::NewGuid())"
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Run each command separately. Use http://127.0.0.1:8000/docs to inspect the actual payloads. Authorize locally and read tasks and notes. Check [routes](../src/assistant/api/app.py), [schemas](../src/assistant/api/schemas.py) and the [demo guide](swagger-demo-guide.md) before adding APIs. Paths below omit /api/v1. Proposed additions are implementation suggestions.

**First working demo** — Connect, open a real seeded note, edit it, reload, then stop the backend and retry without losing the draft. This proves the foundation before investing in ten screens.

## Working schedule

### Backend implementation order

The user requested backend-only work through milestone 5. Keep the PDF's React/UI milestone tasks below unchecked until frontend work begins. Backend checklists for M1–M5 are recorded here.

1. **M1** exposes authenticated settings and runtime limits. Use GET and PATCH /system/settings. The response lists editable fields and settings that need a restart. PATCH accepts the four integer limits shown in its OpenAPI schema. Changes last for the running process. Use the config file or environment for persistent changes and /llm/models for model availability.
2. **M2** adds server-side record queries, deleted-item recovery and safe note update retries. Verify concurrent edits and duplicate requests against SQLite.
3. **M3** adds recurrence edit scopes, date phrase preview and allowed-folder management. Verify time-zone behavior and folder revocation at the service boundary.
4. **M4** connects real assistant streaming to cancellation and recovery, then completes schedule editing and upload cancellation. Verify interruptions and late jobs without a live provider.
5. **M5** exposes structured assistant changes and usage linked to messages and attempts. Verify fallback, all-model failure and cost totals using the offline model.

### Backend milestone completion

#### M1 · Backend foundation

- [x] Authenticated GET/PATCH `/api/v1/system/settings` exposes safe runtime settings, editable limits, restart-required names, and non-persistent runtime behavior.
- [x] Bad-token/unauthenticated behavior and request validation covered by tests.
- [x] **Pass** M1 focused suite passed, including auth, bad patch and safe response checks.

#### M2 · Backend tasks, notes and history

- [x] SQLite-backed text search, stable sort, offset/limit and totals for tasks and notes. Existing no-query API responses retain list shape.
- [x] Deleted notes can be listed and restored. Note PATCH accepts an idempotency key.
- [x] Seed loader handles paged repository results. Record titles are indexed in FTS so seeded title matches work.
- [x] **Pass** search, idempotency, merge/history and restore tests pass. API test includes pagination and deleted-note restoration.

#### M3 · Backend calendar and files

- [x] Existing timezone recurrence expansion, clash detection and workspace-root confinement verified.
- [x] Event updates support one-occurrence overrides and following-occurrence series split. Series recurrence can be updated.
- [x] Authenticated workspace-root list/add/remove endpoints update the shared file boundary immediately. Roots must already exist and are runtime-only; they follow the settings API's non-persistent behavior. Natural-language date interpretation remains a frontend date helper.
- [x] **Pass** DST, override, conflict, file-boundary and recurrence edit scope tests pass.

#### M4 · Backend jobs, streaming and uploads

- [x] Existing job queue, priority, retries, cancellation, SSE/WebSocket demo streaming and resumable upload status/chunk/finalize support.
- [x] Added schedule PATCH and unfinished-upload cancellation endpoints.
- [x] Added authenticated `/assistants/chat/stream`, resumable `/assistants/streams/{id}?after={cursor}`, and DELETE cancellation. Streams use the selected model's `astream`, emit reset events after failed attempts, and persist completed assistant messages only after success.
- [x] **Pass** queue, missed-run/DST, demo stream stop, live assistant chunks/cursor resume, upload resume/safety/cancel and schedule update tests pass.

#### M5 · Backend models, costs and assistants

- [x] Existing model/provider registry, default selection, retries, fallback, usage totals and four assistants verified with deterministic mock models and model-backed streaming.
- [x] Assistant chat includes per-attempt usage details alongside cost, tool events, and changed record outputs.
- [x] **Pass** fallback cost reconciliation and assistant persistence/tool scenarios pass offline.

#### Regression evidence

- [x] Full backend test suite: **56 passed**, two existing dependency warnings, on the repository's configured Python 3.14 environment.
- [x] No packages were added. Changes use existing project dependencies and Python standard library.
- [ ] PDF frontend milestones remain pending. No frontend or design files are in this checkout.

### How to verify milestones 1–5

From the project root, activate the existing virtual environment and run the complete backend suite. On this Windows setup, use a project-local pytest temp directory and run outside the sandbox if asyncio cannot create its local socket inside the sandbox.

```powershell
.\.venv\Scripts\python.exe -m pytest -q --basetemp ".pytest_cache\verify-m1-m5"
```

Expected result is the complete suite passing. Run individual milestone suites when debugging.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_m1_foundation.py tests/integration/test_m1_gaps.py tests/test_config.py
.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_m2_data_layer.py tests/integration/test_m3_api.py
.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_m4_jobs_and_streaming.py
.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_m5_llm_and_assistants.py
```

Use Swagger at `http://127.0.0.1:8000/docs` to check the same APIs manually. Start the server with `..\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000` from `src/assistant` only if the import path is configured; from the repository root use `.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000`. Authorize with the local Bearer token from `.env`.

| Milestone | Automated evidence | Manual API checks | Scope status |
|---|---|---|---|
| M1 | `test_system_settings_are_authenticated_and_update_only_runtime_limits`, `test_config.py`, `test_m1_gaps.py` | GET `/api/v1/health`, then authenticated GET/PATCH `/api/v1/system/settings`. Try missing token, invalid field, valid limit and GET again. | Backend settings API passes. PDF connection screen, token memory, navigation and UI failure banners await frontend. |
| M2 | `test_m2_data_layer.py`; `test_record_paging_search_and_deleted_note_restore`; idempotency/history API test | GET `/api/v1/tasks?q=...&sort_by=title&descending=false&offset=0&limit=1`; repeat for notes. POST/PATCH with the same `Idempotency-Key` and same body twice. DELETE a note, GET notes with `include_deleted=true`, then POST its `/restore`. | Backend paging, search, note recovery, merge/history and retry support pass. Conflict screen, task restore, thousands-row smoothness, interrupted-save draft retention and dual-tab UI scenario are not verified. |
| M3 | `test_recurring_events_dst_overrides_and_clashes`, `test_workspace_boundary_blocks_escape`, `test_live_assistant_stream_cursor_resume_and_workspace_administration` | POST weekly event in a DST zone with an exclusion. GET occurrences across DST. PATCH one occurrence and PATCH future occurrences. Read an allowed file then try `../outside/secret.txt`. Add/remove an existing workspace root and verify the file boundary updates. | Time-zone, exception, occurrence/future split, root administration and workspace confinement pass. Natural-language date entry and calendar visuals are frontend. |
| M4 | `test_streaming_sse_and_websocket_with_cancel`, `test_live_assistant_stream_cursor_resume_and_workspace_administration`, `test_schedules_missed_policies_and_dst`, `test_resumable_upload_safety_cancel_feed_and_cache` | POST `/api/v1/assistants/chat/stream`; observe ordered token events and completion. Reconnect with GET `/api/v1/assistants/streams/{id}?after=1`. DELETE an active stream to stop it. Create/list/update a schedule. Upload chunks by offset, check status, cancel or finalize. | Job queue, demo streaming, live model streaming, cursor resume, stop, schedule edit and resumable upload pass. Frontend concurrent typing and lost-network recovery remain unverified. |
| M5 | `test_retries_cross_provider_fallback_cost_and_exhausted_error`, `test_four_assistants_diego_scenario_and_restart_persistence`, provider/model tests | GET providers/models. POST `/api/v1/assistants/chat` with `mock:echo-mini`. Set a mock fallback and verify `attempts_detail` sums to `cost_usd`. GET usage and usage summary. Use stream endpoint for incremental replies. | Four assistant API paths, model settings, fallback, attempt costs, conversation persistence and streaming orchestration pass. Safe rendered Markdown, UI change cards and user-facing cost displays are frontend items and remain unverified. |

Mark a checkbox complete only when its evidence exists. A passing backend suite verifies tested API and service behavior. It cannot mark PDF screen, accessibility, responsive interaction or visual acceptance points complete before the frontend exists.

The PDF allocates 10 days to UI work (p. 14). It assumes supporting APIs exist. The largest schedule risks are M7–M10. Estimate missing backend work separately on day one. Reassess after M2 and M5. Avoid spending the final day building workflow execution.

| Target | Work | Evidence to retain |
|---|---|---|
| Days 1–3 | M1 (0.5), M2 (1), M3 (1.5) | Connection failures, conflict recovery and time-zone tests |
| Days 4–5.5 | M4 (1), M5 (0.75), M6 (0.75) | Interrupted reply, exact costs and clickable citations |
| Days 5.5–7.5 | M7 (1), M8 (1) | Resumed run, memory control and denied action |
| Days 7.5–9 | M9 (1.5) | Keyboard-built workflow, simulation and recovery |
| Day 10 | M10 (1) | Fresh install, offline tests and release build |

## Rules for every milestone (pp. 15–17)

- [ ] Use React 19, strict TypeScript, Vite, React Router, Redux Toolkit with RTK Query, SCSS and CSS modules. Use React Hook Form with Zod for forms, react-markdown and DOMPurify for model text, ESLint and Prettier for quality.
- [ ] Restrict React Flow to drawing M9, Recharts to basic cost and quality charts and diff to text differences. Build the comparison UI yourself.
- [ ] Handwrite API types, calendar and repeat handling, date helpers, windowing, tables, dialogs, toasts, streaming, reconnection, state transitions, drag and drop, rich editing and undo/redo. Use browser APIs. Check p. 15 before adding dependencies. Avoid UI kits, CSS frameworks, calendar/date libraries, Axios, socket.io and generated clients.
- [ ] Serve assets locally. Use real backend data. Run Vitest, React Testing Library, user-event and MSW (tests only), plus Playwright and axe. Tests must work offline without live model calls.
- [ ] For each screen review normal, loading, empty, error, conflict and offline states against supplied designs. Preserve input, explain recovery, check keyboard focus and contrast. Record inapplicable states and assumptions.
- [ ] Before checking off each milestone, run its scenario and earlier regression tests. Save the test name, result and screenshot or short recording without secrets.

## M1 · App foundation and connection (p. 13)

- [ ] **1.1 Scaffold.** From the root run `npm create vite@latest frontend -- --template react-ts`. Verify React 19 and strict mode. Add the approved dependencies, lockfile, lint, test and build scripts. Organize src into app, api, shared and features. Set a bundle budget now.
- [ ] **1.2 Connect.** Build address and masked token inputs. Restrict destinations to the configured local backend. Use a local Vite proxy in development and same-origin routes in production. Keep the token in memory, explain reconnect on refresh and clear cached data on disconnect.
- [ ] **1.3 Centralize requests.** Write typed RTK Query endpoints with Bearer auth, timeouts, cancellation and friendly errors. Keep secrets out of URLs, Redux logs and diagnostics. Check /health then a protected endpoint to distinguish reachability from authentication.
- [ ] **1.4 Build shell and settings.** Add navigation, design tokens and banners. Read /system/info and inspect /llm/settings. Extend safe settings read/update support and expose restart requirements and key availability without returning keys.
- [ ] **Pass** — Test a bad token, stopped backend, slow response and missing model key independently. Each gives a distinct next action. Fail browser tests on any unapproved network request.

## M2 · Tasks, notes and history (pp. 12–11)

- [ ] **2.1 Extend lists.** /tasks currently filters by status and /notes lists active notes. Add server search, filters, stable sorting, paging and totals to both. Preserve existing consumers. Use /search for cross-record lookup. Add deleted/archived lists and restore actions.
- [ ] **2.2 Build records.** Create list routes, validated create/edit forms and delete/restore controls. Render only visible rows plus a small buffer using scroll position and spacer heights. Keep the selected record stable across page changes.
- [ ] **2.3 Protect saves.** Keep the original version and draft. Reuse one Idempotency-Key per logical retry. Note creation already supports it. Extend note PATCH and verify other retryable writes. Use strict conflicts or expose the current version before overwriting. Handle had_conflict and conflicted_fields as well as HTTP errors.
- [ ] **2.4 Resolve and restore.** Show original, mine and current text. Offer keep mine, accept theirs or combine. Resubmit against the latest version. Use /notes/{id}/history and /notes/{id}/restore/{version} for two-version comparison and confirmed restore.
- [ ] **Pass** — Edit from two tabs, interrupt a save and retry. Prove one write, no lost draft, explicit resolution, working restore and smooth scrolling through thousands of records.

## M3 · Calendar and files (pp. 11–10)

- [ ] **3.1 Test time first.** Create one date module using Intl and native Temporal where available. Test clock changes, overnight events, different week starts and Monday 9 am in another zone.
- [ ] **3.2 Extend events.** Inspect services/calendar.py and /events. Add missing phrase interpretation and preview, recurrence exceptions and edit scopes for one, following or all occurrences. Keep server and browser results consistent.
- [ ] **3.3 Draw the calendar.** Build day, week and month grids. Add create/edit, repeats, exception markers, clash warnings and local/original times. Preview “next Friday 5pm” before saving.
- [ ] **3.4 Manage folders.** Reuse services/files.py and /files/content. Add allowed-root management with backend enforcement. Limit browsing and previews to current roots, show file size and clear cached results when access changes.
- [ ] **Pass** — Display a weekly overnight flight in two zones with one exception. Remove an allowed folder and verify its contents disappear.

## M4 · Streaming, jobs and uploads (pp. 10–9)

- [ ] **4.1 Connect real replies.** /stream/text splits a supplied prompt into words. /assistants/chat is separate. Add streaming assistant output with a run ID, ordered chunks, terminal status and server cancellation. Use authenticated fetch through the shared layer.
- [ ] **4.2 Recover interruptions.** Decode UTF-8 incrementally, buffer incomplete frames and batch rendering. Show partial, stopped, failed and finished states. Abort and cancel on Stop. Retry safely or continue from an acknowledged position.
- [ ] **4.3 Manage work.** Use /jobs and cancel, /schedules, /briefing and /feed/history. Show queued, running, failed and finished jobs, priority, retries and failure reasons. Add reminder and daily briefing editing plus missed-run outcomes where missing.
- [ ] **4.4 Upload.** Wire init, status, chunk and finalize. Pause locally, resume from server progress and add cancellation for unfinished uploads and long imports.
- [ ] **Pass** — Stream multilingual text while uploading and running a job. Drop the connection midway, verify responsive typing, no duplicate text and an honest incomplete state. Check a late reminder after restart.

## M5 · Models, cost and first assistants (pp. 9–8)

- [ ] **5.1 Chat.** Connect general, personalised, calendar and task assistants to /assistants/chat and conversation history. Return structured change details where needed. Link change cards to affected records and refresh lists.
- [ ] **5.2 Render safely.** Sanitize Markdown, disallow active content and remote media, and restrict link destinations. Test untrusted answers.
- [ ] **5.3 Configure models.** Use /llm/providers, /llm/models and /llm/default-model. Show prices and availability. Explain unavailable choices and preserve the working selection.
- [ ] **5.4 Reconcile usage.** Link /llm/usage and its summary to each message and attempt. Show failed tries, fallback, cost and all-model failure. Use fixed precision and round only for display.
- [ ] **Pass** — Simulate timeout then fallback offline. Verify the displayed attempts explain the total and a created task opens from chat.

## M6 · Knowledge and sources (p. 7)

**Backend readiness** — `/rag/index` and `/rag/ask` already support incremental workspace indexing, boundary checks, source references, contradiction warnings and an explicit no-evidence response. The M6 integration test covers these paths. Start the M6 frontend against these APIs. Backend follow-up is needed for visible per-file progress, failure repair and quality-set persistence/scoring, which the current endpoints do not expose.

- [ ] **6.1 Index.** Extend rag/knowledge.py and /rag/index with job progress, changed files, failures and repair. Choose only allowed folders and recheck permissions before returning cached passages.
- [ ] **6.2 Explain answers.** Wire /rag/ask. Return stable passage references and match offsets. Open and highlight the relevant text, compare contradictory sources side by side and show a clear no-evidence state.
- [ ] **6.3 Measure.** Store editable questions and expected sources. Run the set, save dated results and chart the fraction retrieving the expected source. Document the scoring rule.
- [ ] **Pass** — Ask about two conflicting budgets. Show both passages, then revoke a folder and confirm its text cannot reappear.

## M7 · Assistants, runs and memory (p. 6)

- [ ] **7.1 Meetings.** Reuse /workflows/meeting-analyze and workflows/prototype.py. Add transcript selection, speakers, linked tasks and trends across meetings.
- [ ] **7.2 Other outputs.** Add presentation and email draft APIs. Preview downloadable HTML in an isolated sandboxed frame with external requests blocked. Show email drafts only, with no sending action.
- [ ] **7.3 Runs.** Extend /workflows/runs/{thread_id} beyond history. Persist parent, branch, checkpoint, timing and status. Add resume, replay and branch operations, parallel timeline lanes and side-by-side replay comparison.
- [ ] **7.4 Memory.** Build on /memory-facts, why and delete. Add search and edit, show provenance, merges, drops and conflicts.
- [ ] **Pass** — Fail a run halfway, resume without duplicate tasks and compare a changed replay. Verify preview isolation and memory deletion after reload.

## M8 · Safety, control and trust (p. 5)

- [ ] **8.1 Enforce controls in Python.** Add persisted rules for actors, actions, folders and spend. Validate and simulate sample actions before saving. Apply decisions at the service boundary, including background jobs.
- [ ] **8.2 Approve or simulate.** Show action details, preview, approve, deny and timeout. Default expired requests to denial. Add a persistent dry-run indicator and planned actions with no real side effects.
- [ ] **8.3 Audit.** Add searchable, paged audit records and integrity verification with clear results. Reuse M2 windowing. Show hidden personal data categories, permitted reveal controls and unusual spend/file alerts.
- [ ] **8.4 Data rights.** Implement export and erase with scope preview and explicit confirmation. Exercise erasure only with disposable test data.
- [ ] **Pass** — An email containing hidden instructions cannot authorize an action. Show the blocked reason and audit entry. Verify denial, timeout and simulation leave business data unchanged.

## M9 · One entry point and workflow builder (p. 4)

- [ ] **9.1 Route.** Add one message box and backend routing to one or several assistants. Explain selection, collect wrong-assistant feedback and handle no match. Add custom assistant, plugin and tool setup with permissions.
- [ ] **9.2 Define execution.** Store versioned steps, links, conditions, bounded loops, variables, nested workflows and approvals. Validate references and report errors against exact steps. Reuse M8 controls.
- [ ] **9.3 Build the editor.** Support keyboard creation, linking, editing and deletion. Implement undo/redo yourself. Add version comparison and restore. Require a successful dry-run before first execution.
- [ ] **9.4 Automate.** Support schedules, file changes, inbox items, calendar events and completed workflows. Record step outcomes. Define compensating actions for reversible steps and flag anything that cannot be undone.
- [ ] **Pass** — Build a Friday summary with an approval step using only the keyboard. Simulate, restore a version, then fail a later step and inspect rollback in history. Keep M7 email preview draft-only.

## M10 · Monitoring, quality and shipping (pp. 3–2)

- [ ] **10.1 Report.** Build private-data-free run lookup by ID using observability.py and usage records. Show assistant, elapsed time and cost. Add charts, a forecast and budget slider with assumptions and insufficient-data handling.
- [ ] **10.2 Evaluate.** Extend M6 results by request type. Compare two prompt versions on the same cases, showing sample size, score difference and uncertainty. Default crash reports off and preview the opt-in payload locally.
- [ ] **10.3 Verify.** Run offline backend, component and Playwright tests for the main flows. Check keyboard-only navigation, contrast, zero serious axe findings, long-list responsiveness and the M1 bundle limit.
- [ ] **10.4 Ship.** Build frontend/dist, serve it from FastAPI with route refresh support and preserve /api/v1 and /docs. Provide one startup command. Replace machine-specific README links and document configuration, seed, tests, assumptions and limitations.
- [ ] **Pass** — A new user starts a clean copy using only the README, completes the note and assistant demos and explains next quarter’s forecast and its limitations.

## Optional backlog (pp. 1–2)

Only after all ten pass, consider dark and high-contrast themes, a command palette, shortcut help, a plain SVG canvas, offline write queuing, two languages, a measured 10,000-row test and desktop packaging. Keep these separate from mandatory recovery, keyboard and performance work.
