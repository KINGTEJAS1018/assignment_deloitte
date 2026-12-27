# M7 completion checklist — code review

Scope: backend-first review against the M7 requirements recorded in `ui-completion-plan.md` (assignment page 6). This review inspected code and existing acceptance tests; it did not re-extract the original PDF. A checked item has implementation evidence; the table states whether an automated scenario also covers it.

## 7.1 Meetings

- [x] Accept transcript text or a selected workspace file; require exactly one input.
- [x] Reject transcript files outside approved folders.
- [x] Extract summary, speakers and action items; critique and revise incomplete ownership once.
- [x] Save transcript, result, task links and run metadata.
- [x] List/reopen meetings and expose original-meeting trends by speaker and action owner.
- [x] Reuse existing tasks during recovery and return linked task records.

Evidence: `api/app.py` meeting routes; `workflows/prototype.py` MeetingAnalyzerService; `workflows/runs.py` MeetingRunService. Tests cover file boundaries, analysis, task creation, recovery links and trend totals.

Limit: task identity is deterministic per meeting, normalized action text, owner and occurrence. A separate meeting with the same title receives a separate task. Concurrent database writers are protected by the task primary key; external side effects remain outside this workflow.

## 7.2 Draft artifacts

- [x] Generate email subject/body and presentation title/slides/bullets through the LLM gateway.
- [x] Validate structured fields; reject malformed live-provider output.
- [x] Escape model text before constructing HTML; include a restrictive content policy.
- [x] Persist artifacts in SQLite; list, reopen and download them after app recreation.
- [x] Require authentication; use attachment, sandbox CSP and nosniff download headers.
- [x] Expose drafts without an email-send operation.
- [ ] Build and browser-test the frontend sandboxed preview frame.

Evidence: `workflows/drafts.py`, draft routes in `api/app.py`, migration `0007_draft_artifacts.py`. Tests cover structured slides, injected markup, saved draft reopening, authentication and download headers. Dedicated tests reject malformed non-mock provider JSON and invalid email/slide structures without saving artifacts; the basic email test uses the mock fallback.

## 7.3 Runs and recovery

- [x] Persist status, source transcript/model, parent run, checkpoint reference, attempt timing and errors by type.
- [x] Expose checkpoint timestamps and parent IDs for a future timeline.
- [x] Resume a failed run after an app restart using LangGraph state.
- [x] Verify a crash after task persistence resumes without duplicate tasks in the tested scenario.
- [x] Return the saved result when a completed run is resumed.
- [x] Replay into a new run while preserving the original.
- [x] Branch from a selected checkpoint and retain lineage.
- [x] Compare two runs and identify changed result fields.
- [x] Reject reused run IDs and nonexistent checkpoints.
- [ ] Build the frontend timeline, parallel lanes and side-by-side comparison.

Evidence: `workflows/runs.py`, checkpoint code in `workflows/prototype.py`, run routes, migration `0008_m7_records.py`. Automated tests cover failed-run restart recovery, unchanged branch at the task step, changed-transcript replay, comparison and rejected IDs.

Limits: use one application worker. Meeting execution is serialized in that process. A changed-input branch restarts extraction in a new child run; it does not edit an arbitrary node in place. Checkpoint/run timestamps are available; a parallel execution engine is not implemented. Cancellation is durable for queued/in-process runs, but external provider cancellation depends on the provider call returning cancellation promptly.

## 7.4 Memory

- [x] Search active facts and expose provenance/confidence.
- [x] Edit with expected-version checks; reject stale edits.
- [x] Deduplicate identical facts through the memory API and flag different facts about the same subject when saving.
- [x] Persist create/merge/edit/conflict/forget events through MemoryControlService.
- [x] Preserve earlier provenance in event history.
- [x] Forget facts from active lookup and search across app recreation.
- [x] Route assistant-created and repository-created memory through the shared transactional event/history service.
- [x] Re-evaluate duplicates and potential conflicts after edits; reject duplicates with HTTP 409 and record conflicts in history.
- [x] Serialize concurrent memory writes in SQLite and roll back fact/history changes together on failure.
- [ ] Build the frontend memory review/history/conflict controls.

Evidence: MemoryControlService in `services/memory.py`, memory routes and M7 integration scenarios. Forgetting is soft deletion: history remains inspectable. Permanent erasure belongs to M8.

## Verification evidence

Full backend regression previously passed **67 tests, 2 dependency warnings** on Python 3.14. After the meeting identity hardening, the M6/M7 integration file passes **15 tests, 2 dependency warnings**. The warnings originate in LangGraph and Chroma. `git diff --check` reports no whitespace errors.

New regression scenarios cover assistant and repository provenance, normalized duplicate saves, duplicate-edit rejection, conflict history, stale edits, deleted facts, simultaneous saves and edits across independent service instances, atomic rollback after an injected history failure, and five malformed provider draft cases.

## Completion decision

The identified M7 backend gaps are closed: meeting actions have stable meeting-scoped identities, recovery cannot recreate renamed/deleted actions, checkpoint branches are tested, and duplicate run IDs/cancellation are handled. UI acceptance and real-provider content quality remain separate. M7 changes are local and uncommitted.
