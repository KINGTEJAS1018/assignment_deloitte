# Before You Code — Milestone Plans (M1–M10)

> **Assignment Prompt (M1–M10):** *"Write a one-page plan for this milestone: the risks you see, the assumptions you are making, what you could not tell from the brief, and how you will know you are done. Keep it with your submission."*

This is a **compact, evaluator-ready summary** covering all 10 milestones. Full gap rationales live in [gap-log.md](gap-log.md), architecture details live in [one-stop-milestone-guide.md](one-stop-milestone-guide.md), and manual test steps live in [swagger-demo-guide.md](swagger-demo-guide.md).

---

## Status Overview

| Milestones | Status | Notes |
| --- | --- | --- |
| **M1 – M5** | Complete | Foundation, SQLite/Alembic data layer, FastAPI API, async jobs/streaming, LangChain/LangGraph LLM gateway & 4 assistants. |
| **M6 – M7** | Essential Prototype | Workspace RAG indexing + cited/honest Q&A (`0006`), SQLite LangGraph checkpoints, Meeting Analyzer, and user memory controls. |
| **M8 – M10** | Planned (Not Built) | Safety/privacy guardrails, multi-agent coordinator + workflow DSL, and monitoring/eval/packaging. |

---

## M1 — Foundation & Python Core *(Complete)*

- **Risks:** Secret leakage (API keys/tokens) into logs or JSONL run traces; partial runtime settings reload corrupting state; unsafe default paths pointing to OS/system directories.
- **Assumptions:** Single-user local Windows/Linux machine running Python with `.venv`; local directory configured via `ASSISTANT_DATA_DIR` (`./data`).
- **Gaps Resolved (`GAP-01`–`GAP-04`):** Locked precedence to `overrides > ASSISTANT_* env > config.toml > defaults`; split settings into `RUNTIME_MUTABLE` vs `RESTART_REQUIRED`; blocked OS/root paths (`C:\Windows`, `C:\Program Files`, `/etc`, `/`); correlated `X-Request-ID` with `runs/runs.jsonl`.
- **Done When:** Settings precedence & safe reload reject invalid/restart-only changes, secrets are redacted in logs/tracebacks, runs record start/finish/status in `runs/runs.jsonl`, and M1 `pytest` unit/integration tests pass.

---

## M2 — Data Layer *(Complete)*

- **Risks:** SQLite locking under concurrent reads/writes; Alembic failing `ALTER TABLE` on SQLite; broken foreign links or silent data overwrites on sync/merge.
- **Assumptions:** Single SQLite database in WAL mode with `foreign_keys=ON` and `busy_timeout`; repository layer hides ORM details from services.
- **Gaps Resolved (`GAP-05`–`GAP-08`):** Enabled Alembic `render_as_batch=True` (`0001`–`0002`); used unified `search_fts` FTS5 (`unicode61`) index; enforced `CASCADE` for `conversations -> messages` and unlink for peer `entity_links`; set 30-day soft-delete TTL + explicit `expires_at` (`RetentionPolicy`).
- **Done When:** Alembic upgrade/downgrade + backfill runs cleanly, CRUD works across all 6 core entities, FTS5 search matches seeded records, history restore and 3-way merge conflict rules pass in `pytest`.

---

## M3 — Service Layer & Local API *(Complete)*

- **Risks:** Path traversal or symlink escape outside user workspace; duplicate mutations on client retries; DST bugs in recurring calendar events; oversized requests stalling local server.
- **Assumptions:** Single local Bearer token configured via `.env`; FastAPI `/api/v1` + Swagger `/docs` used for both UI/clients and evaluator verification.
- **Gaps Resolved (`GAP-09`–`GAP-11`):** Defaulted `allowed_workspaces = ()` (deny-all until configured) + symlink `is_relative_to()` check in `WorkspaceBoundary`; persisted `Idempotency-Key` responses in `idempotency_records`; used `ZoneInfo` local recurrence with `exdates`, `overrides`, and `clash_hints`.
- **Done When:** Unauthenticated calls return `403`, path escapes fail cleanly, `Idempotency-Key` replays or rejects mismatched payloads, rate (`429`) & size (`413`) limits trigger, and M3 integration tests pass.

---

## M4 — Concurrent Work, Streaming & Background Jobs *(Complete)*

- **Risks:** In-flight jobs lost on crash/restart; slow/blocking jobs starving API requests; client disconnects leaving orphan streams; malicious/corrupt uploads; stale cached briefings.
- **Assumptions:** Local async worker pool bounded by `asyncio.Semaphore(max_concurrent_jobs)` backed by SQLite job & schedule tables (`0004`).
- **Gaps Resolved (`GAP-12`–`GAP-15`):** Added `recover_interrupted()`, exponential backoff, and `dead_letter` queue policy; supported DST schedule missed-job policies (`run_late`, `drop`, `merge`); enforced upload magic-byte + UTF-8 checks; invalidated `CacheService` (`/api/v1/briefing`) via `_data_epoch`.
- **Done When:** High-priority jobs preempt lower ones, dead-letter after retries, resume after restart, SSE (`/api/v1/stream/text`) & WebSocket (`/api/v1/ws/stream`) cancel cleanly on disconnect, and M4 tests pass.

---

## M5 — LLM Gateway & First Assistants *(Complete)*

- **Risks:** API keys leaked in DB/logs/API responses; unexpected high-cost model switches; transient provider timeouts failing user requests; assistants bypassing M3 service validation.
- **Assumptions:** Keys live only in `.env`; evaluator/demo can run offline with `mock:echo-mini` or live with Anthropic Haiku (`anthropic:claude-haiku-5-5`).
- **Gaps Resolved (`GAP-16`–`GAP-19`):** Checked model availability before use/default switch and surfaced warnings when cost is `>= 2.0x` or tier increases; made `llm_retry_*` / `llm_fallback_*` settings-driven; logged per-attempt `llm_usage_records` (including failures) for USD totals; required assistants to ask for clarification when `> 1` item matches.
- **Done When:** Every call passes through `LLMGateway`, retry/fallback ends in `ExhaustedFallbacksError` (`503`) if all fail, secrets never appear in logs/responses, all 4 assistants (`general`, `personalised`, `calendar`, `task`) mutate data via M3 services, and M5 offline tests pass.

---

## M6 — Knowledge & RAG *(Essential Prototype)*

- **Risks:** Indexing files outside allowed workspace folders; re-indexing unchanged files slowly; hallucinated answers when workspace docs lack the answer; missed numeric contradictions across docs.
- **Assumptions:** Local workspace (`./data/workspace`) holds `.txt`, `.md`, `.csv`, `.json` files; prototype keeps retrieval deterministic and lightweight in SQLite (`knowledge_chunks`, `0006`) instead of heavy external vector DBs.
- **Gaps Resolved / Prototype Scope:** Enforced `WorkspaceBoundary` and SHA-256 incremental skip-unchanged indexing; combined `0.5 * keyword + 0.5 * cosine` local 128-dim signed vector hybrid search; detected numeric metric conflicts across indexed chunks; enforced strict abstention (`found: false`) when no relevant chunk matches. *(Deferred in prototype: async mid-file crash recovery, PDF/OCR loaders, offline `MRR`/`Recall@K` harness.)*
- **Done When:** Indexing skips unchanged files on repeat runs, search returns cited chunks, contradictory metrics are flagged, unanswerable questions return honest `"couldn't find"` responses, and M6 prototype tests pass.

---

## M7 — LangGraph Assistants & Long-Term Memory *(Essential Prototype)*

- **Risks:** Long-running agent runs lost on process restart; duplicate tasks extracted from repeated meeting runs; stale or conflicting personal memories written silently without user visibility/control.
- **Assumptions:** LangGraph graph state persists in SQLite (`langgraph_checkpoints`, `langgraph_writes`); meeting notes produce structured action items routed through `TaskService`.
- **Gaps Resolved / Prototype Scope:** Built `SQLiteCheckpointSaver` for thread resume (`thread_id`); wired `MeetingAnalyzerService` (`extract` -> bounded `critique` loop `max 1` -> idempotent `TaskService` creation) with `LiveProgressFeed` events; built `MemoryControlService` with deduplication, subject conflict detection, `"why"` provenance (source/confidence/date), and soft-delete forget. *(Deferred in prototype: HTML Presentation Creator, Email prep assistant, parallel branch partial-failure replay.)*
- **Done When:** Same `thread_id` resumes from SQLite checkpoints without duplicating tasks, progress feed records node steps, and memories expose source/confidence/conflict state and respect forget.

---

## M8 — Safety, Control & Trust *(Planned)*

- **Risks:** Indirect prompt injection via untrusted files/emails triggering destructive tools; unapproved file/data modifications; accidental PII exposure to cloud LLMs; unrecoverable deletion or silent spend spikes.
- **Assumptions:** Policy enforcement wraps all tool calls cleanly before execution; user toggles policies and dry-run mode via settings.
- **Gaps to Resolve Before Coding:** Exact injection severity thresholds (warn vs block), which tools require mandatory `interrupt()` confirmation vs dry-run preview, PII token placeholder scope across sessions, and hash-chain tamper-verification UX.
- **Done When:** Injection payloads fail to trigger unauthorized tools, destructive actions pause for `interrupt()` approval or dry-run preview, PII masks/unmasks cleanly, hash-chained audit logs verify intact, and spend alerts + full export/erasure work.

---

## M9 — Multi-Agent Coordination & Workflow Creator *(Planned)*

- **Risks:** Supervisor misrouting or endless agent handoff loops; runaway loops/recursion in user-authored workflow DSLs; untrusted MCP plugins escaping sandbox permissions; partial workflow failure leaving half-applied mutations.
- **Assumptions:** Supervisor uses one clean routing contract over registered/custom assistants; custom workflows execute deterministically via M4 background jobs & M7 checkpoints.
- **Gaps to Resolve Before Coding:** Correction-learning storage format for supervisor routing, schema/limits for the versioned workflow DSL (`max_steps`, loop bounds), MCP server permission manifest, and compensation/undo semantics on step failure.
- **Done When:** Supervisor routes and adapts after user corrections, custom assistants & sandboxed MCP tools run safely, versioned workflows execute on triggers/schedules with step approval escalation and undo/compensation.

---

## M10 — Monitoring, Evaluation & Packaging *(Planned)*

- **Risks:** Silent quality or cost regressions across prompt/model edits; unverified backup/restore causing data loss; vulnerable dependencies or broken install on clean machines.
- **Assumptions:** All traces, usage rows, and SQLite snapshots live locally inside `ASSISTANT_DATA_DIR` for offline inspection, forecasting, and CLI packaging.
- **Gaps to Resolve Before Coding:** Choice of offline judge rubric & statistical regression threshold across >= 5 categories, RTO/RPO numeric targets for fault-injection drills, opt-in crash bundle redaction rules, and target desktop/CLI packaging format.
- **Done When:** Trace explorer & cost forecaster match recorded runs, LLM-as-judge eval suite blocks regressions, fault-injection restore drills hit RTO/RPO, dependency audit is clean, and packaged CLI installs & passes smoke tests on a fresh venv.
