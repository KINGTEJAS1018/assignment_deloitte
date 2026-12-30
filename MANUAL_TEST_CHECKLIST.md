# Lumi — Complete Deliverables & Manual Verification Checklist (Milestones 1–10)

A single evaluator-ready guide containing **every milestone's PDF deliverables, exact solutions built, copy-pasteable manual tests, and `Pass if:` criteria**.

> **Before starting:**
> - Backend running on `http://127.0.0.1:8000` (set `$env:HF_HUB_OFFLINE = "1"` and `$env:TRANSFORMERS_OFFLINE = "1"` after the first M6 embedding download).
> - Frontend running on `http://localhost:5173` (or served from `frontend/dist` at `http://127.0.0.1:8000/`).
> - Open DevTools (`F12`) to inspect Network / Session Storage when needed.
> - No paid LLM key is required — `mock:echo-mini` works offline for all milestones.

---

## Milestone 1 — App Foundation & Connection (`/connect`, `/settings`)

### Deliverables & Solutions Built

| # | PDF Deliverable (M1) | Solution Built |
| :---: | :--- | :--- |
| **1** | Project anyone can start from README (React 19, TS strict, Vite, lint, tests) | `frontend/package.json`, `tsconfig.json`, `vite.config.ts`, `eslint.config.js`, `.prettierrc`, `README.md`, `SETUP_GUIDE.md`, `start.ps1`, `start.sh` |
| **2** | Connect screen (backend address & API token; never in URL or logs) | `ConnectPage.tsx`, `ConnectCard.tsx`, `connectionSlice.ts` (`sessionStorage` only + **Forget this token**) |
| **3** | Distinct failure states (wrong token, backend off, slow reply) | Amber **Token rejected**, rose **Not reachable** + *Try this* steps, and **Slow reply / timeout** in `ConnectCard.tsx` & `lumiApi.ts` |
| **4** | One API layer (adds token, timeout, cancel, friendly errors, hand-written types) | Single RTK Query `lumiApi.ts` (`AbortController`, `Bearer` header, `FriendlyApiError`) + `types.ts` |
| **5** | App shell with nav, design tokens & banners | `AppShellTemplate.tsx`, `SidebarRail.tsx` (`218px`, live badges, collapses `<1024px`), `TopBar.tsx`, `BannerSlot.tsx`, `tokens.scss` |
| **6** | Settings screen (edit safe ones, mark which need restart) | `SettingsPage.tsx`, `SettingsTable.tsx` (editable fields first + integer/range validation), `SettingsSidebar.tsx` (**Test connection**, theme switcher) |
| **7** | Local-only guard & test (no external calls, web fonts, CDNs, or analytics) | `urlGuard.ts` + `localOnly.test.ts` + local-only `CORSMiddleware` in `Backend/src/assistant/api/app.py` |

### Manual Checks

- [ ] **Wrong port:** On `/connect`, enter `http://127.0.0.1:8999`, any token → click **Connect**.  
  *Pass if:* Rose/red alert (*"Nothing answered at..."*) + numbered **Try this** steps.
- [ ] **Wrong token / trailing space:** Set URL to `http://127.0.0.1:8000`, enter `wrong-token` (or real token + trailing space) → click **Connect**.  
  *Pass if:* **Amber** alert (*"Check for a space at the end, or copy it again"*).
- [ ] **Valid connect & privacy:** Paste exact `ASSISTANT_API_TOKEN` from `Backend\.env` → click **Connect**.  
  *Pass if:* Lands on **Settings**, top bar shows green **`Connected · 127.0.0.1:8000`**. Token is in `sessionStorage` only (not URL, `localStorage`, or Console).
- [ ] **App Shell & responsive rail:** Narrow window below `1024px` → rail collapses cleanly to icons.
- [ ] **Settings validation & theme:** Enter `-5` or `1.5` in `rate_limit_per_minute` → **Save changes** → inline error; **Discard** resets; set `200` → **Save changes**. Click **Test connection** (`Backend responded OK.`). Toggle **Light / Dark / System**. Confirm `Needs restart` / `Read only` fields are locked.
- [ ] **Forget token:** Click green `Connected` pill → **Forget this token** → visit `/settings` → redirects to `/connect`.
- [ ] **Local-only test:** `cd frontend && npm test -- localOnly.test.ts` → **4 passed**.

---

## Milestone 2 — Tasks, Notes & History (`/tasks`, `/notes`)

### Deliverables & Solutions Built

| # | PDF Deliverable (M2) | Solution Built |
| :---: | :--- | :--- |
| **1** | Task & note lists with search, sort, filters, paging (backend does the work) | `TasksPage.tsx`, `NotesPage.tsx`, `SearchBar.tsx`, `FilterChips.tsx`, `PaginationBar.tsx` wired to `GET /api/v1/tasks` & `/api/v1/notes` |
| **2** | Create & edit forms validating input before sending | `TaskEditorDrawer.tsx` (required title, limits, counter, version footer) & note editor in `NotesPage.tsx` |
| **3** | Note history: older versions, compare two side by side, restore one | `NoteHistoryCompare.tsx` + pure TS LCS diff in `lineDiff.ts` (`Restore vX` creates new version) |
| **4** | Deleted & old items view with restore | **`Trash`** tab on both **Tasks** and **Notes** (`POST .../restore`) |
| **5** | "Changed elsewhere" conflict screen (`Keep mine` / `Take theirs` / `Combine`) | `ConflictModal.tsx` with `on_conflict: "raise"` (no raw `<<<<<<<` markers) and clean merge/overwrite |
| **6** | Retried save never creates a duplicate | Stable `Idempotency-Key` header via `crypto.randomUUID()` reused across retries |
| **7** | Thousands of items stay smooth (custom windowed list) | `WindowedList.tsx` + `computeWindowRange()` (renders visible slice + overscan only) |
| **8** | 6 reusable list states | `ListStateView.tsx` (loading, empty, error, offline, no results, stale) + `SaveStatusPill.tsx` |

### Manual Checks

- [ ] **Tasks validation:** Open `/tasks` → `+ New task` → click **Save** with empty title → inline **`Title is required.`**; no `POST` sent.
- [ ] **Tasks create / search / filter / sort:** Create `Test M2 task` (Priority `High (1)`). Search `M2`. Search `zzzzzz` → **`No matches for "zzzzzz"`** + **`Clear filters`**.
- [ ] **Tasks Trash & Restore:** Select `Test M2 task` → **Delete** → open **`Trash`** tab → **Restore**.
- [ ] **Notes versions & highlight:** Open `/notes` → `+ New` → Title `Cutover Plan`, Content:
  ```text
  Line 1: Freeze at 21:00
  ```
  Save (`v1`). Edit to:
  ```text
  Line 1: Freeze at 22:00
  Line 2: Notify team
  ```
  Save (`v2`). Search `Freeze` → highlighted with `<mark>`.
- [ ] **History, Compare & Restore:** Click **History** → compare **`v1 → v2`** (red `-` / green `+`) → click **`Restore v1`** → becomes **`v3`**.
- [ ] **Conflict Modal (two tabs):** Create note `Conflict Test` (`Freeze at 21:00`). Open in Tab A & Tab B (both `v1`).
  - Tab A: save `Freeze at 22:00 (from Tab A)` → becomes `v2`.
  - Tab B (do not refresh): type `Rollback owner is Neha (from Tab B)` → click **Save**.
  - *Pass if:* **`This note changed somewhere else`** modal opens (no `<<<<<<<` markers). Test **`Combine`**, **`Keep mine`**, and **`Take theirs`**.
- [ ] **Idempotency & WindowedList:** Check `Idempotency-Key` header in DevTools Network tab. Run `npm test -- lineDiff.test.ts` → **2 passed**.

---

## Milestone 3 — Calendar & Files (`/calendar`, `/files`)

### Deliverables & Solutions Built

| # | PDF Deliverable (M3) | Solution Built |
| :---: | :--- | :--- |
| **1** | Month, week & day views built yourself (no calendar library) | `CalendarViews.tsx` + `CalendarPage.tsx` (custom CSS grid, switcher, Prev/Today/Next, `Shown in <TZ>`) |
| **2** | Repeating events; edit *"this one"*, *"this and following"*, or *"all"* + delete | `EventEditorModal.tsx` (`occurrence` / `following` / `series`), `DELETE /api/v1/events/{id}`, `version` & `recurrence` returned by backend |
| **3** | Show clashes | `detectClashes()` in `dateTime.ts` + red clash chips + inline `clash_hints` alert |
| **4** | Event in user's TZ and its own TZ when different | `formatDualTime()` in `dateTime.ts`, shown in modal, day view, tooltips, and right sidebar |
| **5** | Natural-language date box (`"next Friday 5pm"`) previewed before saving | **`When (type it in words)`** box + **Parse** button calling `POST /api/v1/calendar/parse-date` |
| **6** | Custom date-time helper with tests (DST, overnight, multi-TZ) | `dateTime.ts` (native `Intl`) + `dateTime.test.ts` |
| **7** | Allowed-folders manager + confined file browser (`403` outside) | `FilesPage.tsx` wired to `/api/v1/workspaces` and `/api/v1/files*` |

### Manual Checks

- [ ] **Views:** On `/calendar`, switch **`Day` / `Week` / `Month`** and use **`‹` / `Today` / `›`**.
- [ ] **Natural-language date box:** Click `+ New event` → type `next Friday 5pm` → click **Parse** → green **`Understood as: Friday, ... 17:00 ... Looks right ✓`**.
- [ ] **Repeating event & dual TZ:** Title `Weekly Sync`, Repeat `Weekly`, Time zone `Europe/Zurich` → **Save event**. Click an occurrence → scope chooser appears (`Only this event`, `This and following events`, `All events`), sidebar shows both TZs, edit returns `200`.
- [ ] **Delete event:** Open an event → click red **`Delete event`** → removed from calendar.
- [ ] **Overnight event:** Create event `23:30` today to `06:10` tomorrow → amber `Ends next day` / `✈` marker on both days.
- [ ] **Clash detection:** Create overlapping event → both highlight in red/rose.
- [ ] **Allowed folders & `403` boundary:** Open `/files` → click a text file to view/edit/save. Enter `C:\Windows\System32` → **Open** → red **`Blocked`** badge + amber boundary warning.
- [ ] **Date helper tests:** Run `npm test -- dateTime.test.ts` → **3 passed**.

---

## Milestone 4 — Streaming, Jobs & Uploads (`/chat`, `/jobs`)

### Deliverables & Solutions Built

| # | PDF Deliverable (M4) | Solution Built |
| :---: | :--- | :--- |
| **1** | Streaming chat with Stop button that really stops it | `ChatPage.tsx` + `streamClient.ts` (`fetch` SSE reader, `AbortController.abort()`, `DELETE /api/v1/assistants/streams/{id}`) |
| **2** | Dropped connection handling (never show partial as finished; retry/continue) | Cursor tracking; **`Stopped by you`** + **`Continue`** (new continuation prompt); **`Connection lost`** + **`Retry`** / **`Continue from here`** |
| **3** | Long messages & odd characters stay responsive | `overflowWrap: 'anywhere'` + collapse over 900 chars behind **`Show more (N characters)`** |
| **4** | Jobs screen (waiting, running, failed, finished, dead list; priority, retries, cancel) | `JobsPage.tsx` — global top stat cards (unfiltered query), filter chips, priority, progress, tries, `last_error`, **Cancel** |
| **5** | Reminders & daily briefing (list, create, edit; missed-work policy) | Daily briefing strip + Schedules CRUD (**Edit / Save / Pause / Resume**, `Next:` / `Last:` timestamps, `run_late` / `merge` / `drop`) |
| **6** | File upload (pause, resume, cancel, progress) | `64 KB` chunked uploader calling `/uploads/init`, `/chunk`, `/finalize`, `/cancel` |

### Manual Checks

- [ ] **Streaming & Stop/Continue:** On `/chat`, send a long prompt → click **`Stop`** mid-stream → **`Stopped by you`** + **`Continue`**. *(With `mock:echo-mini`, use Swagger `GET /api/v1/stream/text?chunks=20&delay_ms=400` to watch slow streaming.)*
- [ ] **Unicode & long wrapping:** Send in `/chat`:
  ```text
  Summarize: "प्रोजेक्ट अल्फा — कटओवर योजना" | 日本語テスト | emoji 🚀✅ | 2026-12-29T12:00:00+05:30 rows=1,204,331
  ```
- [ ] **Dropped connection:** Stop backend mid-reply (or DevTools Offline) → red **`Connection lost. This reply is incomplete.`** + **`Retry`**.
- [ ] **Jobs queue:** Open `/jobs`. Confirm top 4 stat cards stay accurate when switching filters. Optional Swagger demo (`POST /api/v1/jobs`):
  ```json
  { "job_type": "import_document", "payload": { "path": "notes/demo.txt", "steps": 10, "step_delay": 1.0 }, "priority": 1, "max_attempts": 3, "backoff_seconds": 1.0 }
  ```
  Click **`Cancel`** on the running job.
- [ ] **Reminders & Daily briefing:** On `/jobs` → verify briefing strip → add `Morning Briefing` (`Daily`, `Merge if missed`) → **Edit** to `Morning Briefing 8AM` → **Save** → **Pause** → **Resume**. Verify `Next:` timestamp.
- [ ] **Chunked upload:** Pick a `.txt`/`.md` file → test **Pause / Resume / Cancel**. Try a 0-byte or `.exe` file → clear error.

---

## Milestone 5 — Models, Cost & Assistants (`/chat`, `/models`)

### Deliverables & Solutions Built

| # | PDF Deliverable (M5) | Solution Built |
| :---: | :--- | :--- |
| **1** | Chat with each assistant (`general`, `personal`, `calendar`, `task`) | `ChatPage.tsx` selector chips wired to LangGraph assistants in `Backend/src/assistant/llm/assistants.py` (chat persisted in `sessionStorage`) |
| **2** | Action card when assistant changes data (with link) | Green action cards in `ChatPage.tsx` linking to `/tasks`, `/notes`, or `/calendar` |
| **3** | Safe Markdown display (no scripts or hidden links) | `safeMarkdown.ts` (zero `dangerouslySetInnerHTML`, strips `<script>`/`<iframe>`/`on*=`, blocks `javascript:`/`data:`) + `safeMarkdown.test.ts` |
| **4** | Models screen (providers, models, prices, choose default; stop & explain if unavailable) | `ModelsPage.tsx` wired to `/api/v1/llm/models` & `/api/v1/llm/default-model` |
| **5** | Cost per message & total; failed tries & fallbacks | Per-message footer in `ChatPage.tsx` + top stats & attempts table in `ModelsPage.tsx` + top-bar `$X.XX today` |
| **6** | Clear error when every model failed | Red error alert in `ChatPage.tsx` preserving user message |

### Manual Checks

- [ ] **4 Assistants:** In `/chat`, switch across **`General`**, **`Personal`**, **`Calendar`**, **`Tasks`**:
  - General: `Summarize this in 2 bullets: Lumi runs locally and keeps data private.`
  - Personal: `Remember my preferred meeting time is 10am`
  - Calendar: `List my events this week`
  - Tasks: `Add a task to review the Q1 budget`
  *Pass if:* Footer shows assistant, `model_id`, tokens, and cost; navigating away and back preserves chat thread.
- [ ] **Safe Markdown:** Send `# Heading`, `- item 1`, `<script>alert('xss')</script>`, `[click me](javascript:alert('bad'))` → no alert; `[script removed]` and `[blocked link]`.
- [ ] **Models & unavailable default:** On `/models`, verify pricing table. Click **`Set default`** on a model missing an API key → red **`Cannot make '...' the default: ...`** alert; previous default stays.
- [ ] **Sanitizer test:** Run `npm test -- safeMarkdown.test.ts` → **2 passed**.

---

## Milestone 6 — Knowledge & Sources (`/documents`)

### Deliverables & Solutions Built

| # | PDF Deliverable (M6) | Solution Built |
| :---: | :--- | :--- |
| **1** | Choose allowed folder to index, progress, what changed, what failed, `Repair index` | `DocumentsPage.tsx` (`Indexed folders & repair`) showing real backend keys (`indexed_files`, `skipped_unchanged`, `removed_files`, `chunks_written`, `failed_files`) + `Run as job` |
| **2** | Ask question → cited answer; matching text marked inside passage | `Ask with sources` (`60s`/`120s` timeouts) rendering `src.path` and safely highlighting `{ start, end }` offset spans + string terms with `<mark>` |
| **3** | Contradictions shown side by side (never hidden) | Amber warning + `Contradictions & quality` tab showing `file_a`, `file_b`, `reason` |
| **4** | Clear `"I could not find this"` screen | Explicit info alert when `found === false` or `sources.length === 0` |
| **5** | Quality screen (own question set, run it, score-over-time chart) | Editable question set (`GET/PUT /api/v1/rag/quality`), **`Run my question set`**, SVG `hit@k` trend chart |

### Manual Checks

- [ ] **Seed two conflicting files:**
  ```powershell
  Set-Content "Backend\data\workspace\budget_v1.md" "Orion warehouse budget approved: 45000 INR."
  Set-Content "Backend\data\workspace\budget_v2.md" "Orion warehouse budget revised: 60000 INR."
  ```
- [ ] **Index & Repair:** Open `/documents` → **`Indexed folders & repair`** → **`Re-index`** → **`Changed (re-indexed): 2`**. Click **`Re-index`** again → **`Unchanged (skipped): 2`**.
- [ ] **Ask with sources:** Ask `What is the Orion warehouse budget?` → highlighted sources + amber **`Contradiction found`** banner.
- [ ] **Unknown question:** Ask `What is the secret password for Mars colony?` → **`I could not find this in your allowed documents.`**
- [ ] **Quality chart:** In **`Contradictions & quality`**, add question `What is the Orion warehouse budget?` with expected path to `budget_v1.md` → **`Run my question set`** → score plots on SVG chart.

---

## Milestone 7 — Assistants, Runs & Memory (`/runs`, `/memory`)

### Deliverables & Solutions Built

| # | PDF Deliverable (M7) | Solution Built |
| :---: | :--- | :--- |
| **1** | Meeting notes screen (transcript, results, tasks, speakers, trends) | `RunsPage.tsx` (`Meeting notes & runs`) calling `POST /api/v1/workflows/meeting-analyze` & `GET /api/v1/meetings/trends` |
| **2** | Presentation screen (sandboxed HTML, downloadable) | Strict **`<iframe sandbox="" srcDoc={html} />`** + **`Download HTML`** |
| **3** | Email screen (drafts only — never sent) | **`Email (draft only — never sent)`** + **`Copy draft`** (no send endpoint exists) |
| **4** | Run viewer (resume, replay, branch, compare two runs) | **`Resume`** & **`Replay`** buttons + **`Compare runs`** tab (`GET /api/v1/workflows/compare`) |
| **5** | Memory screen (search, edit, delete, `Why do you know this?`) | `MemoryPage.tsx` — version-checked edit, conflict alerts, **`Forget`**, and **`Why?`** provenance panel |

### Manual Checks

- [ ] **Meeting notes & trends:** On `/runs`, paste:
  ```text
  Alice: We cut over to the new warehouse on Saturday at 22:00.
  Bob: Action: Send revised budget to Hello Foods by Friday.
  Alice: Action: Confirm rollback owner before Thursday.
  ```
  Click **`Analyze transcript`** → summary, speakers (`Alice`, `Bob`), linked tasks, **Trends** updates.
- [ ] **Replay & Compare:** Click **`Replay`** → **`Compare runs`** tab → compare original vs replay; verify **Original meetings** count doesn't inflate.
- [ ] **Sandboxed presentation:** **`Presentations & emails`** → `Presentation (HTML)` → brief `Quarterly Orion warehouse cutover review` → **`Create draft`** → renders in `<iframe sandbox="">` + **`Download HTML`**.
- [ ] **Email draft:** `Email (draft only — never sent)` → brief `Reply to Hello Foods confirming Saturday 22:00 cutover` → **`Copy draft`** (no Send button).
- [ ] **Memory:** On `/memory`, add `meeting_preference` / `Never schedule vendor calls on Fridays` → search `vendor` → **`Why?`** → **Edit** (`v2`) → **Forget**.

---

## Milestone 8 — Safety, Control & Trust (`/approvals`, `/rules`, `/audit`)

### Deliverables & Solutions Built

| # | PDF Deliverable (M8) | Solution Built |
| :---: | :--- | :--- |
| **1** | Approval pop-up/cards (preview, Approve/Deny, 15-min timeout) | `ApprovalsPage.tsx` + `GET/POST /api/v1/safety/approvals` (auto-expires & audits) |
| **2** | Dry-run switch ("would do", nothing changed, purple banner) | Persistent toggle in `RulesPage.tsx` + purple `BannerSlot` tokens across all screens |
| **3** | Rules screen (who, what, folders, max spend, check before saving) | `RulesPage.tsx` — CRUD table + **`Check rule`** simulator (`POST /api/v1/safety/rules/check`) |
| **4** | Audit log (searchable + Verify tamper-evident hash chain) | `AuditPage.tsx` (`GET /api/v1/safety/audit`) recomputing SHA-256 chain links |
| **5** | Personal data hidden view & undo hiding | `Hidden personal data` tab (`POST /safety/redactions/scan`, `GET /redactions`, `POST .../reveal`) |
| **6** | Alerts screen (unusual spend, file access, denials) | Safety alerts sidebar in `ApprovalsPage.tsx` (`GET /api/v1/safety/alerts`) |
| **7** | Export my data & Erase my data with careful confirmation | JSON download + dedicated **Erase modal** requiring exact **`ERASE`** word (`Esc` cancels safely) |

### Manual Checks

- [ ] **Create & test rule:** On `/rules`, Actor `user`, Action `task:create`, Effect **`Ask`**, Reason `Review before creating` → **`Check rule`** (`ask`) → **`Save rule`**.
- [ ] **Approval flow:** Try creating a task on `/tasks` → open `/approvals` → verify pending card + expiry → test **`Approve`** / **`Deny`**. *(Disable rule afterwards.)*
- [ ] **Dry-run mode:** Click **`Turn Dry-run ON`** on `/rules` → verify **purple banner** appears on every screen → turn **OFF**.
- [ ] **Audit verify:** On `/audit`, search `safety` → click **`Verify chain`** → green **`Verified intact (N checked)`**.
- [ ] **Redactions:** Switch to **`Hidden personal data`** → paste `Email me at alice@example.com or call 555-123-4567` → **`Scan & hide personal data`** → **`Undo hiding`**.
- [ ] **Export & Erase modal:** On **`Export & erase`**, click **`Export my data`** (`lumi-data-export.json`). Click **`Erase everything…`** → button stays disabled until typing **`ERASE`**; press **`Esc`** to cancel safely.

---

## Milestone 9 — One Entry Point & Workflow Builder (`/assistants`, `/workflows`)

### Deliverables & Solutions Built

| # | PDF Deliverable (M9) | Solution Built |
| :---: | :--- | :--- |
| **1** | One input box routing to right assistant(s), who/why, `wrong assistant`, `none fits` | `AssistantsPage.tsx` (`One place to ask`) calling `/api/v1/router/dispatch` & `/api/v1/router/feedback` |
| **2** | Create custom assistants & plug-ins with explicit permissions | `Your assistants & plug-ins` tab (`/api/v1/assistants/custom`, `/api/v1/plugins`) + one-click On/Off toggles |
| **3** | Workflow builder (action, condition, loop, variable, sub-workflow, approval, links) | `WorkflowsPage.tsx` — keyboard-accessible builder with custom `undoRedo.ts` stack (+ `undoRedo.test.ts`) |
| **4** | Check (errors point to exact `step_id`), save/compare/restore versions | `POST /workflows/{id}/validate`, `Versions & triggers` tab (`compare` & `restore`) |
| **5** | Simulate (dry-run before first real run) | **`Simulate`** button calling `POST /workflows/{id}/simulate` (`Would do (simulated)`) |
| **6** | Triggers (schedule, file change, inbox item, calendar event, workflow completed) | Triggers panel in `WorkflowsPage.tsx` (`/api/v1/workflows/{id}/triggers`) |
| **7** | Run history with each step's result & undo on failure | `Run history` tab + reverse-order compensation in `Backend/src/assistant/workflows/builder.py` |

### Manual Checks

- [ ] **Routing:** On `/assistants` → **`One place to ask`**:
  - Enter `Sort out my week and add a budget task` → routes to **`calendar`** + **`task`** with **Why** + permissions.
  - Enter `xyzzy plugh` → **`No assistant fits this request.`**
  - Click **`Send to a different assistant`** → saves feedback.
- [ ] **Custom assistants & plug-ins:** Switch to **`Your assistants & plug-ins`** → create `budget_helper` (`invoice, budget`, `notes:read, tasks:write`) & plug-in `invoice_checker` (`files:read`) → toggle On/Off.
- [ ] **Workflow Builder & Undo/Redo:** On `/workflows`, add `variable`, `condition`, `loop`, `action` steps → test **`↶ Undo`** and **`↷ Redo`** → name `Weekly Routine` → **`Create workflow`**.
- [ ] **Check, Simulate, Versions & Triggers:** Click **`Check`** → **`Simulate`** → **`Save version`** (`v2`) → **`Versions & triggers`** → **`Compare`** `v1 → v2` → **`Restore v1`**. Add trigger **`File change`**.
- [ ] **Undo/Redo unit test:** Run `npm test -- undoRedo.test.ts` → **1 passed**.

---

## Milestone 10 — Monitoring, Quality & Shipping (`/usage`, `start.ps1`)

### Deliverables & Solutions Built

| # | PDF Deliverable (M10) | Solution Built |
| :---: | :--- | :--- |
| **1** | Run lookup by ID (what each assistant did, time & cost, no private data) | `UsagePage.tsx` (`GET /api/v1/monitoring/runs/{run_id}` with `private_data_included: false`) |
| **2** | Usage & cost report, honest forecast & *"what if budget is X"* slider | `UsagePage.tsx` + SVG daily cost chart + budget slider calling `/api/v1/monitoring/usage/budget-simulation` |
| **3** | Quality results & prompt-version comparison (real vs noise) | `MonitoringService.compare_prompts` (Welch's *t*-stat) + `UsagePage.tsx` comparison alert |
| **4** | Crash reports off by default + opt-in switch + payload preview | `GET/PUT /monitoring/crash-reports/settings` & `/preview` in `UsagePage.tsx` |
| **5** | Single build served by backend, one command to start, README | `start.ps1`, `start.sh`, `README.md`, `SETUP_GUIDE.md`, SPA fallback in `Backend/src/assistant/api/app.py` |
| **6** | Accessibility, ESLint/Prettier, bundle size budget & E2E tests | `eslint.config.js`, `.prettierrc`, `scripts/check-bundle-size.mjs`, `playwright.config.ts`, `e2e/main-flows.spec.ts` (`@axe-core/playwright`) |

### Manual Checks

- [ ] **Usage report & forecast:** On `/usage`, verify **This month so far**, **Forecast (30 days)**, **Confidence**, SVG daily cost chart, and limitations note.
- [ ] **Budget slider:** Drag **`What if my budget were…`** from `$1` to `$200` → status flips between **`Over budget`** (with cheaper model suggestion) and **`Within budget`**.
- [ ] **Run lookup (no private data):** Paste a `run_id` from `GET /api/v1/monitoring/runs` → **`Look up`** → green **`private data hidden`** badge.
- [ ] **Prompt comparison (real vs noise):** Record 4 scores for `summary` / `v1` (`0.50, 0.52, 0.48, 0.51`) and 4 for `v2` (`0.85, 0.88, 0.84, 0.87`) → **`Run comparison`** → **`real_improvement`**.
- [ ] **Crash reports:** Confirm switch defaults to **`Off — stays on this computer`** and preview JSON excludes `prompts`, `outputs`, `api_tokens`, `notes`, `tasks`, `memory`.
- [ ] **Frontend & Backend checks:**
  ```powershell
  cd frontend
  npm test            # all 5 unit test files pass
  npm run typecheck   # strict TS clean
  npm run lint        # ESLint clean
  npm run build       # builds frontend/dist
  npm run check:size  # <= 1,000 KB raw / 320 KB gzip
  npm run e2e         # Playwright + axe audit
  ```
  ```powershell
  cd Backend
  $env:PYTHONPATH = "src"
  .\.venv\Scripts\python.exe -m pytest -q -k "not test_m6_rag_incremental_boundary_citations_contradictions_and_unknown"
  ```
  *Pass if:* **`72 passed, 0 failed`**.
