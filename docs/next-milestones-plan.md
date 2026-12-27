# Remaining milestones: M7–M10

This plan follows the assignment checklist in `docs/ui-completion-plan.md`. M6 is committed. M7 backend includes the shared memory service and duplicate/conflict checks on edits. See m7-verification-checklist.md. Complete each milestone's backend contract before its UI acceptance check.

## M7 - assistants, runs and memory

Backend implementation is complete for the scoped M7 contract. See [M7 backend guide](m7-backend-guide.md) for endpoints, tested requirements, and operating limits.

- [x] Meeting transcript selection, persisted summaries/speakers/linked tasks, and trends.
- [x] Structured email/presentation drafts, durable artifacts and protected HTML downloads.
- [x] Persisted run status/timing/lineage, checkpoint resume, replay, branch and comparison.
- [x] Memory API search/edit, provenance and merge/conflict/forget history.
- [x] Route assistant-created facts through the M7 memory service and recheck conflicts/duplicates on edit.
- [x] Crash-after-side-effect recovery, restart persistence, changed replay and memory deletion tests.
- [x] Stable meeting-scoped action identity, all-checkpoint branching, queued cancellation and duplicate run-ID protection.
- [ ] Frontend preview isolation, timeline/comparison screens and memory UI.

## M8 — safety and control

- [x] 8.1 Persist and validate allow/ask/deny rules and enforce decisions at the background-job enqueue boundary.
- [x] 8.2 Implement approval requests with approve/deny, expiry-to-denial, and durable dry-run decisions.
- [x] 8.3 Add hash-linked audit records and an integrity check endpoint.
- [x] 8.4 Add scoped export and erasure with preview and explicit confirmation; test erasure against disposable data.
- [x] M8 backend acceptance: denied actions are blocked, expired approvals deny, and audit integrity is verifiable.

## M9 — unified entry and workflows

M9 starts only after the M8 execution boundary is active. The backend plan is to keep workflow definitions declarative, validate every reference before saving, and execute each side effect through `SafetyControlService` with an idempotency key.

- [ ] 9.1 Route one user request to one or more assistants with an inspectable routing decision.
- [ ] 9.2 Define a validated workflow schema supporting steps, variables, nested workflows, approvals, and useful step-level errors.
- [ ] 9.3 Build a keyboard-accessible editor with undo/redo, versions, restore, and required dry run before first execution.
- [ ] 9.4 Implement schedule, file, inbox, calendar, and workflow-completion triggers; record step outcomes and compensating actions where possible.
- [ ] M9 acceptance: create, simulate, execute, interrupt, recover, and inspect a workflow without duplicating effects.

Implementation order: routing decision schema and no-match response; workflow/version tables and validation; dry-run simulation; persistent run/step state; guarded step execution and recovery; trigger adapters; then frontend editor APIs. Every step must retain input/output summaries, policy decision, attempt number and error category.

## M10 — observe, evaluate, and ship

M10 consumes the run, usage, audit and evaluation records already produced by M1-M9. It must never expose prompts, document contents, API keys or private memory in reports.

- [ ] 10.1 Add run lookup and cost/latency summaries, charts, forecast, and budget scenarios with explicit assumptions.
- [ ] 10.2 Extend the M6 quality set by request type; compare two prompt versions on identical cases with sample size and uncertainty. Keep crash reporting opt-in with payload preview.
- [ ] 10.3 Run backend and frontend acceptance checks, including keyboard access, contrast, long lists, security boundaries, and bundle size.
- [ ] 10.4 Serve the built UI from FastAPI with route refresh; preserve API/docs routes and provide one startup command. Update setup, limitations, and manual verification docs.
- [ ] M10 acceptance: fresh checkout and one documented setup path can run the complete application.

Implementation order: private run lookup and cost/latency aggregation; forecast and budget scenarios with explicit assumptions; request-type quality sets and paired prompt comparisons; opt-in crash payload preview; full offline/browser acceptance checks; frontend build serving and fresh-checkout documentation.

## Working order

1. Keep M7 changes in a separate commit from completed M6.
2. Complete M7 backend and focused tests, then M7 UI.
3. Build M8 policy enforcement before allowing M9 workflows to execute.
4. Build M9 execution and editor on the M8 controls.
5. Finish M10 integration, evaluation, and delivery checks.

Do not mark an item complete from a passing backend test alone when its requirement describes a screen or human interaction.
