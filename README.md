# Lumi — Local Desktop Assistant (Milestones 1–10)

A complete **local-first personal assistant** built across **10 milestones** with a **FastAPI + SQLite + Alembic + LangGraph + Chroma** backend (`Backend/`) and a **React 19 + TypeScript (strict) + Vite + SCSS** frontend (`frontend/`) structured with **Atomic Design**.

> **Scope & Compliance:** Runs entirely on the user's machine with no external web fonts, CDN scripts, analytics, or remote images. Every API request is strictly confined to the configured local backend origin.

---

## Table of Contents

1. [System Architecture](#system-architecture)
2. [Folder Structure](#folder-structure)
3. [Tech Stack & PDF Compliance](#tech-stack--pdf-compliance)
4. [Quick Start (One Command)](#quick-start-one-command)
5. [Manual Development Mode](#manual-development-mode)
6. [Core Data Flows](#core-data-flows)
7. [Key Business Logics (M1–M10)](#key-business-logics-m1m10)
8. [Backend API Summary (v1)](#backend-api-summary-v1)
9. [Testing, Linting & Quality Checks](#testing-linting--quality-checks)
10. [Security, Privacy & Documented Assumptions](#security-privacy--documented-assumptions)

---

## System Architecture

```mermaid
flowchart LR
    U["User Browser"] --> FE["React 19 + TypeScript + Vite (frontend/)"]
    FE -->|"Bearer Token + Local-Only Guard"| API["FastAPI /api/v1 (Backend/)"]
    API --> SVC["Services Layer (Tasks, Notes, Calendar, Files, Safety, Monitoring)"]
    API --> LLM["LLMGateway (Anthropic/AICP + mock:echo-mini fallback)"]
    API --> RAG["KnowledgeService (Chroma + SentenceTransformers)"]
    API --> WF["LangGraph Meeting Analyzer + Workflow Builder"]
    API --> Q["Background Jobs, Schedules, Uploads & SSE Streams"]
    SVC --> DB[("SQLite + FTS5 (Alembic 0001-0012)")]
    WF --> DB
    Q --> DB
    LLM --> DB
    RAG --> CH[("Local Chroma Vector Store")]
    RAG --> FS[("Allowed Workspace Folders Only")]
```

In production mode (`start.ps1` / `start.sh`), FastAPI serves the built SPA from `frontend/dist` directly at `http://127.0.0.1:8000/`.

---

## Folder Structure

```text
.
├── README.md                  # Evaluator & onboarding guide
├── .gitignore                 # Protects .env, .venv, data/*.db, node_modules, dist
├── start.ps1 / start.sh       # One-command build & start scripts
├── Backend/
│   ├── main.py                # Uvicorn entrypoint (auto-runs Alembic 0012 + seed + worker)
│   ├── alembic/versions/      # Migrations 0001 through 0012 (head)
│   ├── src/assistant/
│   │   ├── config.py          # Config precedence & runtime-safe reload
│   │   ├── safety_context.py  # Trusted ContextVar actor/approval + @guarded decorator
│   │   ├── api/               # FastAPI app.py (12 Swagger groups) & Pydantic schemas.py
│   │   ├── db/                # SQLAlchemy 2.0 ORM models, repositories, FTS5, Lumora seed
│   │   ├── services/          # records, calendar, files, hooks, memory, safety, monitoring
│   │   ├── jobs/              # priority queue, DST-safe scheduler, chunked uploads, cache, feed
│   │   ├── llm/               # LLMGateway, pricing/fallback registry, 4 LangGraph assistants
│   │   ├── rag/               # Incremental workspace RAG (Chroma + SentenceTransformers)
│   │   └── workflows/         # Durable meeting checkpoints, drafts, routing, workflow builder
│   └── tests/                 # Unit & integration pytest suite (72 offline tests passing)
└── frontend/
    ├── e2e/                   # Playwright E2E + axe accessibility tests
    ├── scripts/               # Bundle size budget verifier (check-bundle-size.mjs)
    ├── eslint.config.js       # ESLint flat config
    ├── .prettierrc            # Prettier formatting config
    └── src/
        ├── api/               # urlGuard.ts, lumiApi.ts (RTK Query), streamClient.ts, types.ts
        ├── store/             # Redux Toolkit store + connectionSlice (sessionStorage token)
        ├── styles/            # tokens.scss (Lumi light/dark/dry-run tokens) & global.scss
        ├── utils/             # dateTime.ts, lineDiff.ts, safeMarkdown.ts, undoRedo.ts + tests
        ├── components/
        │   ├── atoms/         # Button, Input, Badge, BrandMark, Textarea, Select, SkeletonBar
        │   ├── molecules/     # FormField, AlertBox, StatusPill, SearchBar, FilterChips, PaginationBar, SaveStatusPill, ListStateView
        │   ├── organisms/     # SidebarRail, TopBar, BannerSlot, ConnectCard, SettingsTable, SettingsSidebar, WindowedList, ConflictModal, TaskEditorDrawer, NoteHistoryCompare, CalendarViews, EventEditorModal
        │   └── templates/     # AppShellTemplate (218px rail, 54px top bar, single banner slot)
        └── pages/             # Connect, Settings, Tasks, Notes, Calendar, Files, Chat, Jobs, Models, Documents, Runs, Memory, Approvals, Rules, Audit, Assistants, Workflows, Usage
```

---

## Tech Stack & PDF Compliance

| Area | Used | Compliance |
| :--- | :--- | :--- |
| Frontend core | React 19, TypeScript (`strict`), Vite, React Router | Allowed |
| Data & state | Redux Toolkit + RTK Query (single data layer) | Allowed |
| Styling | SCSS + CSS Modules with Lumi design tokens (light, dark, purple dry-run) | Allowed (no Tailwind/MUI/Bootstrap/Chakra) |
| Custom-built (no library) | Day/Week/Month calendar, `Intl` date/TZ helper, `WindowedList`, modals/dialogs, LCS `lineDiff`, `safeMarkdown` sanitizer, `fetch` SSE streaming/reconnect, `undoRedo` stack, hand-written API types | Matches PDF "Build It Yourself" rules |
| Testing & quality | Vitest, Playwright, `@axe-core/playwright`, ESLint, Prettier, bundle size script | Allowed |
| Backend | Python 3.12+, FastAPI, SQLAlchemy 2.0 + `aiosqlite`, Alembic (`0012`), LangGraph, Chroma, SentenceTransformers, pytest | Complete M1–M10 |

---

## Quick Start (One Command)

### Prerequisites
- **Python 3.12+**
- **Node.js 20+ (LTS)** and **npm**
- **Git**

### Run
```powershell
git clone https://github.com/KINGTEJAS1018/assignment_deloitte.git
cd assignment_deloitte
Copy-Item Backend\.env.example Backend\.env
```
Note the `ASSISTANT_API_TOKEN` inside `Backend\.env` (leaving `AICP_API_KEY` blank keeps the offline `mock:echo-mini` model active). Then start everything:

- **Windows (PowerShell):** `.\start.ps1`
- **macOS / Linux:** `chmod +x start.sh && ./start.sh`

Open **`http://127.0.0.1:8000/`**, enter `http://127.0.0.1:8000` and your `ASSISTANT_API_TOKEN`, and click **Connect**.

---

## Manual Development Mode

**Terminal 1 — Backend:**
```powershell
cd Backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
$env:PYTHONPATH = "src"
.\.venv\Scripts\uvicorn.exe main:app --host 127.0.0.1 --port 8000 --reload
```

**Terminal 2 — Frontend:**
```powershell
cd frontend
npm install
npm run dev
```
Open **`http://localhost:5173`** (Swagger UI is available at `http://127.0.0.1:8000/docs`).

---

## Core Data Flows

### 1. Auth, Local-Only Guard & Connection Flow (M1)
```mermaid
sequenceDiagram
    participant U as User
    participant UI as ConnectPage / RTK Query
    participant G as urlGuard.ts
    participant API as FastAPI /api/v1
    U->>UI: Enter Backend URL + API Token
    UI->>G: assertSameBackendOrigin(baseUrl, targetUrl)
    alt External origin or wrong port
        G-->>UI: Block request (external_blocked)
    else Same origin
        UI->>API: GET /api/v1/system/info (Bearer Token, 8s timeout)
        API-->>UI: 200 OK / 403 Token rejected / Timeout / Unreachable
        UI-->>U: Save token in sessionStorage only or show distinct error state
    end
```

### 2. Streaming Chat, Stop & Cursor Reconnect (M4 & M5)
```mermaid
sequenceDiagram
    participant UI as ChatPage
    participant SC as streamClient.ts
    participant API as FastAPI /assistants/chat/stream
    participant GW as LLMGateway
    UI->>SC: startAssistantStream(assistant, message)
    SC->>API: POST /api/v1/assistants/chat/stream
    API->>GW: Run assistant graph with retry & fallback
    loop Token events
        API-->>SC: SSE id:cursor event:token
        SC-->>UI: Append token safely via parseSafeMarkdown
    end
    alt User clicks Stop
        UI->>SC: AbortController.abort() + DELETE /streams/{id}
        SC-->>UI: Mark message "Stopped by you" (never "Done")
    else Connection drops
        SC-->>UI: Mark "Connection lost" + Retry / Continue from cursor
    else Completed
        API-->>SC: event:completed (reply, actions, tokens, cost_usd)
        SC-->>UI: Render action cards & exact cost
    end
```

### 3. Safety Policy, Approval, Dry-Run & Tamper-Evident Audit (M8)
```mermaid
sequenceDiagram
    participant Call as API / Service / Job
    participant Gate as SafetyControlService
    participant DB as SQLite (BEGIN IMMEDIATE)
    Call->>Gate: decide(actor, action, payload)
    Gate->>DB: Load matching rules (deny > ask > allow) + check dry_run flag
    alt Dry-run active
        Gate->>DB: Append hash-chained audit record (dry_run / would_decide)
        Gate-->>Call: Return "Would do" (no mutation)
    else Denied or scope exceeded
        Gate->>DB: Append hash-chained audit record (denied)
        Gate-->>Call: Raise 403 AccessDeniedError + alert entry
    else Ask rule matched
        Gate->>DB: Create 15-min ApprovalRequest + audit record
        Gate-->>Call: Return approval_required (approval_id, expires_at)
    else Allowed
        Gate->>DB: Append hash-chained audit record (allow)
        Gate-->>Call: Execute action
    end
```

### 4. Workflow Builder Execution & Automatic Undo on Failure (M9)
```mermaid
flowchart LR
    T["Trigger or Manual Run"] --> V["Validate Steps & Cycles (exact step_id)"]
    V --> SIM{"Dry-run Simulate?"}
    SIM -- Yes --> WD["Record 'Would do' Trace (Zero Side Effects)"]
    SIM -- No --> EX["Execute: variable / condition / loop / subworkflow / approval / action"]
    EX --> OK{"All Steps Succeeded?"}
    OK -- Yes --> DONE["Save Run + Fire workflow_completed Triggers"]
    OK -- No --> COMP["Walk Undo Stack in Reverse (Soft-delete Created Tasks/Notes)"]
    COMP --> FAIL["Save Failed Run with Compensated Steps Log"]
```

---

## Key Business Logics (M1–M10)

| Milestone | Business Logic & Rules |
| :--- | :--- |
| **M1 — Foundation** | Config precedence: CLI / runtime override > environment (`.env`) > `config.toml` > defaults. `SettingsManager` separates *applies now* from *needs restart* fields. Local-only `CORSMiddleware` allows only local Vite origins. Sensitive values/tokens are redacted from JSON logs and never stored in URLs or git. |
| **M2 — Tasks, Notes & History** | Backend performs search (`FTS5`), sort, filter, and pagination. Retried creates/updates send a persistent `Idempotency-Key` so duplicates are never created. Optimistic versioning (`expected_version`) triggers HTTP `409` conflicts handled via 3-way merge / `ConflictModal` (`Keep mine` / `Take theirs` / `Combine`). Soft-delete + Trash/Restore for both tasks and notes. Restoring an older note version creates a **new** head version (never destroys history). `WindowedList` renders only visible rows + overscan for smooth scrolling at thousands of items. |
| **M3 — Calendar & Files** | Custom `dateTime.ts` uses native `Date` + `Intl.DateTimeFormat` for dual timezones, midnight-spanning events, DST clock-change detection, and clash detection. Repeating events support `single`, `this_and_following`, and `all` edit scopes plus `exdates`/`overrides`. `POST /api/v1/calendar/parse-date` previews natural phrases (`"next Friday 5pm"`) before saving. `WorkspaceBoundary` resolves canonical paths and rejects anything outside user-approved folders with HTTP `403`. |
| **M4 — Streaming, Jobs & Uploads** | Priority `JobQueueService` persists retries, exponential backoff, `dead_letter` status, and cancellation. `SchedulerService` handles DST-aware schedules with `run_late`, `merge`, and `drop` missed-work policies. `UploadService` accepts chunked offset uploads with pause, resume, and cancel. `CacheService` caches the daily briefing with invalidation. |
| **M5 — Models, Cost & Assistants** | Single `LLMGateway` tracks per-attempt tokens, latency, errors, and exact USD cost; retries and falls back across configured models. Switching default model validates availability first and stops with a clear reason if unreachable. Four LangGraph assistants (`general`, `personalised`, `calendar`, `task`) return action cards linking to changed records. `safeMarkdown.ts` strips `<script>`/`<iframe>` and blocks `javascript:`/`data:` links without `dangerouslySetInnerHTML`. |
| **M6 — Knowledge & RAG** | Incremental SHA-256 indexing into local persistent Chroma (`SentenceTransformers` CPU embeddings) — only changed files are re-embedded. Retrieval combines keyword overlap + cosine similarity; every returned source is re-verified against its approved folder and file hash. Numeric contradiction hints are surfaced side by side (never hidden). Absence of supporting passages returns an explicit *"I could not find this"* response. Quality set evaluates `hit@k` over time. |
| **M7 — Runs, Drafts & Memory** | `MeetingAnalyzerService` checkpoints LangGraph state in SQLite (`extract -> critique -> idempotent tasks`), supports resume after crash, replay, checkpoint branching, and side-by-side comparison. Original-meeting trends exclude replays so counts never inflate. Email/presentation drafts escape model text and render inside `<iframe sandbox="">` with no send endpoint. `MemoryControlService` uses `BEGIN IMMEDIATE` writer locking for atomic dedupe, conflict flagging, version-checked edits, provenance (`Why?`), and soft-forget history. |
| **M8 — Safety & Trust** | Policy rule precedence: `deny` > `ask` > `allow`, scoped by `folder_prefix` and `max_spend_usd`. `ask` creates a 15-minute approval request (expired approvals auto-deny and audit). Persistent `dry_run` mode blocks mutations and shows a purple banner across every screen. Audit records form a **SHA-256 hash chain** verified by recomputing sequence links and hashes. PII redaction scans/masks emails, phones, SSNs, cards, and API keys; reveal requires `private_data:reveal`. Erase requires a preview snapshot token **and** typing `ERASE` in a modal (`Esc` cancels safely). |
| **M9 — Routing & Workflows** | Single-entry router scores built-in + custom assistants, supports multi-intent routing, explains why, handles `none_fits`, and logs "wrong assistant" feedback. Custom assistants and plug-ins store explicit permissions and one-click on/off toggles. Workflow validator reports exact `step_id` errors (duplicate IDs, unknown types, missing expressions/prompts/targets, invalid loop bounds, cycles). Immutable versioning supports compare & restore. Failure triggers reverse-order compensation of created tasks/notes. |
| **M10 — Monitoring & Shipping** | Run lookup by ID aggregates assistant steps, tokens, duration, and cost with `private_data_included: false`. Usage report provides daily cost series + honest linear 30-day forecast with confidence level and explicit limitations. Budget slider simulates surplus/deficit and suggests cheaper enabled models. Prompt comparison uses **Welch's *t*-statistic** (`|t| >= 2.0`, `n >= 3`) to distinguish `real_improvement`/`real_regression` from `noise` or `insufficient_data`. Crash reports are **off by default** with an opt-in toggle and sanitized payload preview. |

---

## Backend API Summary (v1)

All routes except `/api/v1/health` require `Authorization: Bearer <ASSISTANT_API_TOKEN>`.

1. **System:** `GET /health`, `GET /system/info`, `GET|PATCH /system/settings`
2. **Tasks:** `GET|POST /tasks`, `PATCH|DELETE /tasks/{id}`, `POST /tasks/{id}/restore`
3. **Notes & Search:** `GET|POST /notes`, `PATCH|DELETE /notes/{id}`, `POST /notes/{id}/restore`, `GET /notes/{id}/history`, `POST /notes/{id}/restore/{version}`, `GET /search`
4. **Calendar:** `GET|POST /events`, `PATCH /events/{id}`, `POST /calendar/parse-date`
5. **Workspace Files:** `GET|POST|DELETE /workspaces`, `GET|POST|DELETE /files`, `GET /files/content`
6. **Jobs, Realtime & Cache:** `GET /stream/text`, `WS /ws/stream`, `GET /feed/history`, `GET /hooks`, `GET /briefing`, `GET|POST /jobs`, `POST /jobs/{id}/cancel`, `GET|POST /schedules`, `PATCH /schedules/{id}`, `POST /uploads/init`, `GET /uploads/{id}`, `PUT /uploads/{id}/chunk`, `POST /uploads/{id}/finalize`, `POST /uploads/{id}/cancel`
7. **LLM Gateway:** `GET /llm/providers`, `GET|POST /llm/models`, `PUT /llm/models/{id}`, `PUT /llm/default-model`, `PATCH /llm/settings`, `GET /llm/usage`, `GET /llm/usage/summary`
8. **Assistants:** `POST /assistants/chat`, `POST /assistants/chat/stream`, `GET|DELETE /assistants/streams/{id}`, `GET /conversations/{id}`, `GET /memory-facts`
9. **RAG & M7 Runs/Drafts/Memory:** `POST /rag/index`, `POST /rag/index/jobs`, `POST /rag/ask`, `GET|PUT /rag/quality`, `POST /rag/quality/run`, `GET /rag/quality/runs`, `POST /workflows/meeting-analyze`, `GET /meetings`, `GET /meetings/trends`, `GET /meetings/{run_id}`, `POST /workflows/runs/{run_id}/resume|replay|branch`, `GET /workflows/compare`, `POST /drafts/{kind}`, `GET /drafts`, `GET /drafts/{id}`, `GET /drafts/{id}/download`, `POST /memory-facts`, `GET /memory-facts/search`, `PATCH|DELETE /memory-facts/{id}`, `GET /memory-facts/{id}/why|history`
10. **Safety & Control:** `POST /safety/decide`, `GET|POST /safety/rules`, `POST /safety/rules/check`, `PATCH|DELETE /safety/rules/{id}`, `GET /safety/approvals`, `POST /safety/approvals/{id}`, `GET /safety/audit`, `GET|PUT /safety/mode`, `POST /safety/private-data/reveal`, `POST /safety/redactions/scan`, `GET /safety/redactions`, `POST /safety/redactions/{id}/reveal`, `GET /safety/alerts`, `POST /safety/export`, `POST /safety/erase`
11. **Routing, Plug-ins & Workflow Builder:** `POST /router/dispatch`, `GET|POST /router/feedback`, `GET|POST /assistants/custom`, `PATCH|DELETE /assistants/custom/{id}`, `GET|POST /plugins`, `PATCH|DELETE /plugins/{id}`, `GET|POST /workflows`, `GET|PUT /workflows/{id}`, `POST /workflows/{id}/validate`, `GET /workflows/{id}/versions`, `GET /workflows/{id}/versions/compare`, `POST /workflows/{id}/versions/{v}/restore`, `POST /workflows/{id}/simulate`, `POST /workflows/{id}/run`, `GET /workflows/{id}/runs`, `GET|POST /workflows/{id}/triggers`, `DELETE /workflows/triggers/{id}`, `POST /workflows/triggers/fire`
12. **Monitoring & Quality:** `GET /monitoring/runs`, `GET /monitoring/runs/{run_id}`, `GET /monitoring/usage/report`, `GET /monitoring/usage/budget-simulation`, `POST /monitoring/quality/results`, `GET /monitoring/quality/summary`, `GET /monitoring/quality/compare`, `GET|PUT /monitoring/crash-reports/settings`, `GET /monitoring/crash-reports/preview`

---

## Testing, Linting & Quality Checks

### Backend (offline pytest)
```powershell
cd Backend
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m pytest -q -k "not test_m6_rag_incremental_boundary_citations_contradictions_and_unknown"
```
Result: **`72 passed, 0 failed`**. *(The single deselected M6 RAG test downloads `sentence-transformers/all-MiniLM-L6-v2` on first run and needs internet access once.)*

### Frontend
```powershell
cd frontend
npm test           # Vitest: localOnly, lineDiff/windowing, dateTime/DST, safeMarkdown, undoRedo
npm run typecheck  # TypeScript strict check
npm run lint       # ESLint
npm run build      # Production build -> frontend/dist
npm run check:size # Bundle budget check (<= 1,000 KB raw / 320 KB gzip)
npm run e2e        # Playwright E2E + axe accessibility checks (app must be running)
```

---

## Security, Privacy & Documented Assumptions

- **No secrets in repo:** `.env`, `*.db`, `Backend/.venv`, `Backend/data/`, `frontend/node_modules`, and `frontend/dist` are gitignored.
- **Token handling:** `ASSISTANT_API_TOKEN` stays in `sessionStorage` only — never appended to URLs or printed in logs.
- **Untrusted model output:** Rendered via `safeMarkdown.ts` (no `dangerouslySetInnerHTML`); generated presentations/emails render inside `<iframe sandbox="">`.
- **Single-worker design:** Background scheduling and meeting task coordination assume one FastAPI worker process.
- **M8 `max_spend_usd` scope:** Enforced and audited via `/api/v1/safety/decide` and `/api/v1/safety/rules/check`.
- **M9 simplified execution notes:** `/router/dispatch` invokes built-in assistants when `execute=true`; `workflow_completed` triggers chain automatically while the other 4 trigger types are fired via `/api/v1/workflows/triggers/fire`.
- **UI icons:** Simple Unicode icons are currently used pending custom SVG icon assets.
