# Before You Code — How We Approached Each Milestone (M1–M10)

A quick summary of the initial thinking and first steps taken before writing code for each milestone.

---

## M1 — Foundation & Python Core *(Complete)*
- **First thing to figure out:** Where config, secrets, logs, and run records live locally, and which settings win when multiple sources disagree (`overrides > env > config.toml > defaults`).
- **How to approach it first:** Lock down the local `./data` folder, build the settings loader + redacting logger + JSONL run tracker first, and get `pytest` passing before building any features on top.

## M2 — Data Layer *(Complete)*
- **First thing to figure out:** Which core entities the assistant owns (`tasks`, `notes`, `events`, `conversations`, `messages`, `memories`) and how deletes, links, and schema changes behave in SQLite.
- **How to approach it first:** Set up SQLite WAL mode with Alembic migrations, put a clean repository layer over the tables so services never touch raw SQL, and wire FTS5 search + seed data early.

## M3 — Service Layer & Local API *(Complete)*
- **First thing to figure out:** How to expose user data cleanly over `/api/v1` while keeping every file read/write trapped inside approved workspace folders and preventing duplicate writes on retries.
- **How to approach it first:** Build isolated domain services (`TaskService`, `NoteService`, `CalendarService`, `FileService`) with `WorkspaceBoundary` checks first, then wrap them in FastAPI routes protected by Bearer auth and `Idempotency-Key`.

## M4 — Concurrent Work, Streaming & Background Jobs *(Complete)*
- **First thing to figure out:** Which work shouldn't block API requests (long jobs, scheduled runs, file uploads) and how interrupted jobs recover if the app restarts.
- **How to approach it first:** Persist the job queue and schedules in SQLite first so crashes don't lose work, bound concurrency with an async semaphore, and stream progress over SSE/WebSockets with clean cancellation.

## M5 — LLM Gateway & First Assistants *(Complete)*
- **First thing to figure out:** How to route every model call through one place with `.env`-only keys, automatic retries/fallbacks, cost tracking, and zero direct DB tampering by agents.
- **How to approach it first:** Build the single LangChain `LLMGateway` + model registry and usage logger before writing any assistant prompts, then wire the 4 assistants so all data changes go through M3 services.

## M6 — Knowledge & RAG *(Essential Prototype)*
- **First thing to figure out:** How to index only allowed workspace files incrementally (without re-reading unchanged files) and ensure the assistant admits when the docs don't have the answer.
- **How to approach it first:** Hash files with SHA-256 to skip unchanged docs, store chunks in SQLite with hybrid keyword + vector scoring, check for conflicting numbers, and return `found: false` instead of guessing.

## M7 — LangGraph Assistants & Long-Term Memory *(Essential Prototype)*
- **First thing to figure out:** How multi-step agent runs survive restarts without creating duplicate tasks, and how users stay in control of what the assistant remembers about them.
- **How to approach it first:** Back LangGraph with SQLite checkpoints (`thread_id`), route extracted meeting tasks through `Idempotency-Key` + `TaskService`, and attach source/confidence/conflict status + soft-delete forget to every memory.

## M8 — Safety, Control & Trust *(Planned)*
- **First thing to figure out:** Where untrusted content enters the system (files, emails) and which actions are risky enough to require user approval or PII masking before touching external LLMs.
- **How to approach it first:** Add a policy check wrapper around every tool call (`allow`, `ask`, `dry-run`) plus PII masking before prompts leave the machine, and log actions in a tamper-evident audit trail.

## M9 — Multi-Agent Coordination & Workflow Creator *(Planned)*
- **First thing to figure out:** How one supervisor picks the right assistant reliably and how user-built workflows (loops, conditions, MCP tools) stay bounded and reversible.
- **How to approach it first:** Define one simple routing contract for the supervisor, keep custom workflows as versioned step definitions running on top of M4/M7 jobs & checkpoints, and enforce step/permission limits.

## M10 — Monitoring, Evaluation & Packaging *(Planned)*
- **First thing to figure out:** How to prove quality, latency, and cost haven't regressed after changes, and how to package the app so someone else can install and verify it cleanly.
- **How to approach it first:** Build an automated evaluation suite over saved traces first, run backup/restore drills against the SQLite store, and then package the CLI/dependencies cleanly.
