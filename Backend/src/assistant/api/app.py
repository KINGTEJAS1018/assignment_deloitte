"""FastAPI local HTTP API (v1) wired to M1 observability, M2 async DB, and M3 services."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
import time
import uuid
from collections import deque
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, Query, Request, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles

from assistant.api.schemas import (
    AssistantChatRequest,
    EventCreate,
    EventUpdate,
    DraftCreateRequest,
    FileWrite,
    JobCreate,
    LLMDefaultModelRequest,
    LLMModelUpdate,
    LLMModelUpsert,
    LLMSettingsPatch,
    MeetingAnalyzeRequest,
    MeetingReplayRequest,
    MemoryFactCreate,
    MemoryFactUpdate,
    NoteCreate,
    NoteUpdate,
    RagAskRequest,
    RagIndexRequest,
    RagQualitySet,
    ScheduleCreate,
    ScheduleUpdate,
    SystemSettingsPatch,
    TaskCreate,
    TaskUpdate,
    UploadInitRequest,
    WorkspaceRootRequest,
    PolicyRuleRequest, PolicyRuleUpdateRequest, PolicyRuleCheckRequest,
    PolicyDecisionRequest, ApprovalDecisionRequest, DataScopeRequest, SafetyModeRequest,
    RedactionScanRequest, RouteDispatchRequest, RouteFeedbackRequest,
    CustomAssistantCreate, CustomAssistantUpdate, PluginCreate, PluginUpdate,
    WorkflowCreateRequest, WorkflowUpdateRequest, WorkflowRunRequest,
    WorkflowTriggerCreate, WorkflowTriggerFireRequest,
    DateParseRequest, QualityEvalCreateRequest, CrashReportSettingsRequest,
)
from assistant.config import Settings, SettingsManager
from assistant.db.migrations import current_revision
from assistant.db.repositories import AssistantRepository
from assistant.errors import AccessDeniedError, AssistantError, ConflictError, RateLimitError
from assistant.jobs import (
    CacheService,
    JobQueueService,
    LiveProgressFeed,
    SchedulerService,
    UploadService,
)
from assistant.llm import AssistantOrchestrator, LLMGateway, ModelRegistryService
from assistant.logging_setup import redact_sensitive_data
from assistant.observability import RunTracker
from assistant.rag import KnowledgeService
from assistant.services import (
    CalendarService,
    EventHookBus,
    FileService,
    NoteService,
    TaskService,
    WorkspaceBoundary,
)
from assistant.services.calendar import parse_natural_date
from assistant.services.safety import SafetyControlService
from assistant.services.monitoring import MonitoringService
from assistant.safety_context import approval_id as safety_approval
from assistant.workflows import MeetingAnalyzerService, MemoryControlService
from assistant.workflows.drafts import DraftService
from assistant.workflows.runs import MeetingRunService
from assistant.workflows.routing import RoutingService
from assistant.workflows.builder import WorkflowBuilderService

_REQUEST_ID: ContextVar[str] = ContextVar("assistant_request_id", default="")
_BEARER = HTTPBearer(auto_error=False)


class _RateLimiter:
    def __init__(self) -> None:
        self._hits: deque[float] = deque()

    def check(self, limit_per_minute: int) -> None:
        now = time.monotonic()
        cutoff = now - 60.0
        while self._hits and self._hits[0] < cutoff:
            self._hits.popleft()
        if len(self._hits) >= limit_per_minute:
            raise RateLimitError(limit_per_minute)
        self._hits.append(now)


def _hash_request(method: str, path: str, body: dict[str, Any]) -> str:
    canonical = json.dumps({"m": method, "p": path, "b": body}, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


_OPENAPI_TAGS = [
    {"name": "1. System", "description": "Health & runtime configuration/observability status."},
    {"name": "2. Tasks", "description": "Task CRUD with Idempotency-Key & optimistic merge."},
    {"name": "3. Notes & Search", "description": "Notes CRUD, git-style merge, version history/restore & FTS5 search."},
    {"name": "4. Calendar", "description": "Timezone-aware events, DST recurrence & clash hints."},
    {"name": "5. Workspace Files", "description": "File operations strictly inside allowed workspaces."},
    {"name": "6. M4 Jobs, Realtime & Cache", "description": "Streaming (SSE/WS), feed history, jobs, schedules, uploads, hooks & briefing cache."},
    {"name": "7. M5 LLM Gateway", "description": "Providers, models/pricing, default validation/warnings, retries/fallback & cost usage."},
    {"name": "8. M5 Assistants", "description": "LangGraph assistants (general, personalised, calendar, task), conversations & memory facts."},
    {"name": "9. M6 & M7 Prototype", "description": "Minimal RAG Q&A, durable LangGraph meeting workflow & user-controlled long-term memory."},
    {"name": "10. M8 Safety & Control", "description": "Rules CRUD & pre-check, approvals, dry-run mode, audit verify, redactions, alerts, export & erase."},
    {"name": "11. M9 Routing & Workflows", "description": "Single-entry router, feedback, custom assistants, plugins/tools, workflow builder, versions, simulate & triggers."},
    {"name": "12. M10 Monitoring & Quality", "description": "Privacy-safe run lookup, cost forecast & budget simulator, prompt quality comparisons & opt-in crash reports."},
]


def create_app(
    settings_manager: SettingsManager,
    repo: AssistantRepository,
    *,
    db_path: Path | str | None = None,
    hooks: EventHookBus | None = None,
    tracker: RunTracker | None = None,
    feed: LiveProgressFeed | None = None,
    job_queue: JobQueueService | None = None,
    scheduler: SchedulerService | None = None,
    uploads: UploadService | None = None,
    cache: CacheService | None = None,
    model_registry: ModelRegistryService | None = None,
    llm_gateway: LLMGateway | None = None,
    orchestrator: AssistantOrchestrator | None = None,
    knowledge_service: KnowledgeService | None = None,
    meeting_analyzer: MeetingAnalyzerService | None = None,
    memory_control: MemoryControlService | None = None,
    lifespan: Any = None,
) -> FastAPI:
    """Create the FastAPI application with M1-M7 prototype layers wired cleanly."""
    app = FastAPI(
        title="Local Desktop Assistant API (Milestones 1–7 Prototype)",
        version="v1",
        openapi_tags=_OPENAPI_TAGS,
        description=(
            "Local-first assistant backend. Click **Authorize** (top right) with your "
            "`ASSISTANT_API_TOKEN` before calling protected endpoints."
        ),
        lifespan=lifespan,
    )

    hook_bus = hooks or EventHookBus(repo)
    task_svc = TaskService(repo, hook_bus)
    note_svc = NoteService(repo)
    cal_svc = CalendarService(repo, hook_bus)
    boundary = WorkspaceBoundary(settings_manager.current.allowed_workspaces)
    file_svc = FileService(boundary)
    limiter = _RateLimiter()
    run_tracker = tracker or RunTracker(settings_manager.current)

    progress_feed = feed or LiveProgressFeed()
    jobs_svc = job_queue or JobQueueService(repo._sessions, settings_manager, progress_feed, run_tracker)
    sched_svc = scheduler or SchedulerService(repo._sessions, jobs_svc, progress_feed)
    upload_svc = uploads or UploadService(repo._sessions, boundary, settings_manager, progress_feed)
    cache_svc = cache or CacheService(repo._sessions)
    registry_svc = model_registry or ModelRegistryService(repo._sessions, settings_manager)
    gateway_svc = llm_gateway or LLMGateway(
        repo._sessions, settings_manager, registry_svc, run_tracker=run_tracker
    )
    memory_svc = memory_control or MemoryControlService(repo._sessions)
    assistant_svc = orchestrator or AssistantOrchestrator(
        gateway_svc, repo, cal_svc, task_svc, note_svc, memory_service=memory_svc
    )
    resolved_db = Path(db_path) if db_path is not None else (settings_manager.current.data_dir / "assistant.db")
    rag_svc = knowledge_service or KnowledgeService(
        repo._sessions,
        boundary,
        gateway_svc,
        feed=progress_feed,
        persist_directory=Path(os.environ.get("ASSISTANT_CHROMA_DIR", str(settings_manager.current.data_dir / "chroma"))),
    )
    meeting_svc = meeting_analyzer or MeetingAnalyzerService(
        resolved_db, gateway_svc, task_svc, feed=progress_feed
    )
    meeting_runs = MeetingRunService(repo._sessions, meeting_svc)
    draft_svc = DraftService(gateway_svc, repo._sessions)
    safety_svc = SafetyControlService(repo._sessions)
    routing_svc = RoutingService(repo._sessions)
    builder_svc = WorkflowBuilderService(repo._sessions, task_service=task_svc, note_service=note_svc)
    monitoring_svc = MonitoringService(
        repo._sessions,
        run_tracker=run_tracker,
        alembic_revision=current_revision(db_path) if db_path else None,
    )
    assistant_streams: dict[str, dict[str, Any]] = {}

    def _stream_event(stream_id: str, cursor: int, event: str, data: dict[str, Any]) -> str:
        return (
            f"id: {cursor}\nevent: {event}\ndata: "
            + json.dumps({"stream_id": stream_id, "cursor": cursor, **data}, ensure_ascii=False)
            + "\n\n"
        )

    def _append_stream_event(stream: dict[str, Any], event: str, data: dict[str, Any]) -> None:
        cursor = len(stream["events"]) + 1
        stream["events"].append((cursor, event, data))

    def _error_json(http_status: int, code: str, message: str, details: dict[str, Any] | None = None) -> JSONResponse:
        token = settings_manager.current.api_token
        clean_msg = redact_sensitive_data(message).replace(token, "[REDACTED]")
        return JSONResponse(
            status_code=http_status,
            content={
                "code": code,
                "message": clean_msg,
                "details": details or {},
                "run_id": _REQUEST_ID.get("") or None,
            },
        )

    @app.exception_handler(AssistantError)
    async def _on_assistant_error(_req: Request, exc: AssistantError) -> JSONResponse:
        return _error_json(exc.status_code, exc.code, exc.message, exc.details)

    @app.exception_handler(ValueError)
    async def _on_value_error(_req: Request, exc: ValueError) -> JSONResponse:
        return _error_json(status.HTTP_422_UNPROCESSABLE_CONTENT, "validation_error", str(exc))

    @app.middleware("http")
    async def _guard_and_observe(request: Request, call_next: Any) -> Any:
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        ctx_token = _REQUEST_ID.set(req_id)
        approval_token = safety_approval.set(request.headers.get("X-Approval-ID"))
        settings = settings_manager.current
        try:
            content_len = request.headers.get("content-length")
            if content_len and int(content_len) > settings.max_request_bytes:
                return _error_json(
                    status.HTTP_413_CONTENT_TOO_LARGE,
                    "payload_too_large",
                    f"Request exceeds max_request_bytes ({settings.max_request_bytes}).",
                )
            body = await request.body()
            if len(body) > settings.max_request_bytes:
                return _error_json(
                    status.HTTP_413_CONTENT_TOO_LARGE,
                    "payload_too_large",
                    f"Request exceeds max_request_bytes ({settings.max_request_bytes}).",
                )

            if request.url.path != "/api/v1/health":
                try:
                    limiter.check(settings.rate_limit_per_minute)
                except RateLimitError as exc:
                    return _error_json(exc.status_code, exc.code, exc.message, exc.details)

            with run_tracker.track(run_id=req_id):
                response = await call_next(request)

            response.headers["X-Request-ID"] = req_id
            response.headers["X-API-Version"] = "v1"
            return response
        finally:
            _REQUEST_ID.reset(ctx_token)
            safety_approval.reset(approval_token)

    def _require_auth(
        credentials: HTTPAuthorizationCredentials | None = Depends(_BEARER),
    ) -> None:
        expected = settings_manager.current.api_token
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise AccessDeniedError("Missing or malformed Bearer token.")
        if not secrets.compare_digest(credentials.credentials.strip(), expected):
            raise AccessDeniedError("Invalid API token.")

    async def _idempotent(
        request: Request,
        idem_key: str | None,
        payload: dict[str, Any],
        action: Any,
        *,
        status_code: int = status.HTTP_200_OK,
    ) -> JSONResponse:
        if idem_key:
            req_hash = _hash_request(request.method, request.url.path, payload)
            cached = await repo.get_idempotency(idem_key)
            if cached is not None:
                if cached["request_hash"] != req_hash:
                    raise ConflictError(
                        f"Idempotency-Key '{idem_key}' was reused with a different payload.",
                        details={"idempotency_key": idem_key},
                    )
                return JSONResponse(status_code=cached["status_code"], content=cached["response"])

            result = await action()
            await repo.save_idempotency(
                key=idem_key,
                method=request.method,
                path=request.url.path,
                request_hash=req_hash,
                status_code=status_code,
                response=result,
            )
            return JSONResponse(status_code=status_code, content=result)

        return JSONResponse(status_code=status_code, content=await action())

    # ------------------------------------------------------------------
    # 1. System
    # ------------------------------------------------------------------
    @app.get("/api/v1/health", tags=["1. System"], summary="Health check (no auth required)")
    async def health() -> dict[str, str]:
        return {"status": "ok", "api_version": "v1"}

    def settings_view(active: Settings) -> dict[str, Any]:
        editable = tuple(SystemSettingsPatch.model_fields)
        return {
            "values": {
                "app_name": active.app_name,
                "environment": active.environment,
                "data_dir": str(active.data_dir),
                "api_host": active.api_host,
                "api_port": active.api_port,
                "allowed_workspaces": [str(path) for path in active.allowed_workspaces],
                **{name: getattr(active, name) for name in editable},
            },
            "editable": list(editable),
            "restart_required": sorted(SettingsManager.RESTART_REQUIRED),
            "changes_persist_on_restart": False,
        }

    @app.get("/api/v1/system/settings", tags=["1. System"], dependencies=[Depends(_require_auth)])
    async def get_system_settings() -> dict[str, Any]:
        return settings_view(settings_manager.current)

    @app.patch("/api/v1/system/settings", tags=["1. System"], dependencies=[Depends(_require_auth)])
    async def patch_system_settings(body: SystemSettingsPatch) -> dict[str, Any]:
        updates = body.model_dump(exclude_none=True)
        active = settings_manager.reload(updates) if updates else settings_manager.current
        return settings_view(active)

    @app.get("/api/v1/workspaces", tags=["5. Workspace Files"], summary="List approved workspace roots", dependencies=[Depends(_require_auth)])
    async def list_workspaces() -> dict[str, Any]:
        return {"items": [str(path) for path in boundary.allowed_roots]}

    @app.post("/api/v1/workspaces", tags=["5. Workspace Files"], summary="Approve a workspace root", dependencies=[Depends(_require_auth)])
    async def add_workspace(body: WorkspaceRootRequest) -> dict[str, Any]:
        candidate = Path(body.path).expanduser().resolve()
        if not candidate.exists() or not candidate.is_dir():
            raise AssistantError(
                "Workspace path must be an existing directory.",
                code="invalid_workspace",
                status_code=422,
            )
        roots = list(boundary.allowed_roots)
        if candidate not in roots:
            roots.append(candidate)
            active = settings_manager.reload({"allowed_workspaces": tuple(roots)})
            boundary.replace_roots(active.allowed_workspaces)
        return {"items": [str(path) for path in boundary.allowed_roots]}

    @app.delete("/api/v1/workspaces", tags=["5. Workspace Files"], summary="Remove an approved workspace root", dependencies=[Depends(_require_auth)])
    async def remove_workspace(path: str = Query(min_length=1, max_length=1000)) -> dict[str, Any]:
        candidate = Path(path).expanduser().resolve()
        roots = [root for root in boundary.allowed_roots if root != candidate]
        if len(roots) != len(boundary.allowed_roots):
            active = settings_manager.reload({"allowed_workspaces": tuple(roots)})
            boundary.replace_roots(active.allowed_workspaces)
        return {"items": [str(item) for item in boundary.allowed_roots]}

    @app.get("/api/v1/system/info", tags=["1. System"], summary="Inspect config, Alembic revision & recent runs", dependencies=[Depends(_require_auth)])
    async def system_info() -> dict[str, Any]:
        s = settings_manager.current
        return {
            "app_name": s.app_name,
            "api_version": "v1",
            "alembic_revision": current_revision(db_path) if db_path else None,
            "data_dir": str(s.data_dir),
            "allowed_workspaces": [str(p) for p in boundary.allowed_roots],
            "rate_limit_per_minute": s.rate_limit_per_minute,
            "max_concurrent_jobs": s.max_concurrent_jobs,
            "max_upload_bytes": s.max_upload_bytes,
            "llm_default_model": s.llm_default_model,
            "llm_fallback_models": list(s.llm_fallback_models),
            "recent_runs": run_tracker.list_runs(limit=10),
        }

    # ------------------------------------------------------------------
    # 2. Tasks
    # ------------------------------------------------------------------
    @app.post("/api/v1/tasks", tags=["2. Tasks"], summary="Create task (supports Idempotency-Key)", dependencies=[Depends(_require_auth)])
    async def create_task(
        body: TaskCreate,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        async def _do() -> dict[str, Any]:
            return await task_svc.create(**body.model_dump(), changed_by="api")

        return await _idempotent(
            request,
            idempotency_key,
            body.model_dump(mode="json"),
            _do,
            status_code=status.HTTP_201_CREATED,
        )

    @app.get("/api/v1/tasks", tags=["2. Tasks"], summary="List tasks", dependencies=[Depends(_require_auth)])
    async def list_tasks(
        status_filter: str | None = Query(default=None, alias="status"),
        q: str | None = Query(default=None, max_length=500),
        sort_by: str = Query(default="updated_at", pattern="^(updated_at|created_at|title|priority|due_at)$"),
        descending: bool | None = None, offset: int | None = Query(default=None, ge=0, le=1_000_000),
        limit: int | None = Query(default=None, ge=1, le=200), include_deleted: bool = False,
    ) -> Any:
        legacy = all(value is None for value in (q, descending, offset, limit)) and not include_deleted and status_filter is None
        result = await task_svc.list(status=status_filter, q=q, sort_by=sort_by,
                                     descending=True if descending is None else descending,
                                     offset=0 if offset is None else offset, limit=limit,
                                     include_deleted=include_deleted)
        return result["items"] if legacy and not include_deleted and isinstance(result, dict) else result

    @app.patch("/api/v1/tasks/{task_id}", tags=["2. Tasks"], summary="Update task (optimistic merge)", dependencies=[Depends(_require_auth)])
    async def update_task(
        task_id: str,
        body: TaskUpdate,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        async def _do() -> dict[str, Any]:
            res = await task_svc.update(task_id, **body.model_dump(), changed_by="api")
            return {
                "record": res.record,
                "had_conflict": res.had_conflict,
                "conflicted_fields": res.conflicted_fields,
            }

        return await _idempotent(request, idempotency_key, body.model_dump(mode="json"), _do)

    @app.delete("/api/v1/tasks/{task_id}", tags=["2. Tasks"], summary="Soft-delete task", dependencies=[Depends(_require_auth)])
    async def delete_task(task_id: str) -> dict[str, Any]:
        return await task_svc.delete(task_id, changed_by="api")

    @app.post("/api/v1/tasks/{task_id}/restore", tags=["2. Tasks"], summary="Restore a deleted task", dependencies=[Depends(_require_auth)])
    async def restore_task(task_id: str) -> dict[str, Any]:
        return await task_svc.restore(task_id, changed_by="api")

    # ------------------------------------------------------------------
    # 3. Notes & Search
    # ------------------------------------------------------------------
    @app.post("/api/v1/notes", tags=["3. Notes & Search"], summary="Create note", dependencies=[Depends(_require_auth)])
    async def create_note(
        body: NoteCreate,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        async def _do() -> dict[str, Any]:
            return await note_svc.create(**body.model_dump(), changed_by="api")

        return await _idempotent(
            request,
            idempotency_key,
            body.model_dump(mode="json"),
            _do,
            status_code=status.HTTP_201_CREATED,
        )

    @app.get("/api/v1/notes", tags=["3. Notes & Search"], summary="List active notes", dependencies=[Depends(_require_auth)])
    async def list_notes(
        q: str | None = Query(default=None, max_length=500),
        sort_by: str = Query(default="updated_at", pattern="^(updated_at|created_at|title)$"),
        descending: bool | None = None, offset: int | None = Query(default=None, ge=0, le=1_000_000),
        limit: int | None = Query(default=None, ge=1, le=200), include_deleted: bool = False,
    ) -> Any:
        legacy = all(value is None for value in (q, descending, offset, limit))
        result = await note_svc.list(q=q, sort_by=sort_by, descending=True if descending is None else descending, offset=0 if offset is None else offset,
                                   limit=limit, include_deleted=include_deleted)
        if legacy and not include_deleted and isinstance(result, dict):
            return result["items"]
        return result

    @app.patch("/api/v1/notes/{note_id}", tags=["3. Notes & Search"], summary="Update note (3-way git-style merge)", dependencies=[Depends(_require_auth)])
    async def update_note(
        note_id: str, body: NoteUpdate, request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        async def _do() -> dict[str, Any]:
            res = await note_svc.update(note_id, **body.model_dump(), changed_by="api")
            return {"record": res.record, "had_conflict": res.had_conflict,
                    "conflicted_fields": res.conflicted_fields}
        return await _idempotent(request, idempotency_key, body.model_dump(mode="json"), _do)

    @app.delete("/api/v1/notes/{note_id}", tags=["3. Notes & Search"], summary="Soft-delete note", dependencies=[Depends(_require_auth)])
    async def delete_note(note_id: str) -> dict[str, Any]:
        return await note_svc.delete(note_id, changed_by="api")

    @app.post("/api/v1/notes/{note_id}/restore", tags=["3. Notes & Search"], summary="Restore a deleted note", dependencies=[Depends(_require_auth)])
    async def restore_note(note_id: str) -> dict[str, Any]:
        return await note_svc.restore(note_id, changed_by="api")

    @app.get("/api/v1/notes/{note_id}/history", tags=["3. Notes & Search"], summary="View note version history", dependencies=[Depends(_require_auth)])
    async def note_history(note_id: str) -> list[dict[str, Any]]:
        return await note_svc.history(note_id)

    @app.post("/api/v1/notes/{note_id}/restore/{target_version}", tags=["3. Notes & Search"], summary="Restore note to earlier version", dependencies=[Depends(_require_auth)])
    async def restore_note_version(note_id: str, target_version: int) -> dict[str, Any]:
        return await note_svc.restore_version(note_id, target_version, changed_by="api")

    @app.get("/api/v1/search", tags=["3. Notes & Search"], summary="Full-text search (FTS5)", dependencies=[Depends(_require_auth)])
    async def search(
        q: str = Query(min_length=1), limit: int = Query(default=20, ge=1, le=100)
    ) -> list[dict[str, Any]]:
        return await note_svc.search(q, limit=limit)

    # ------------------------------------------------------------------
    # 4. Calendar
    # ------------------------------------------------------------------
    @app.post("/api/v1/events", tags=["4. Calendar"], summary="Create event (supports recurrence & clash hints)", dependencies=[Depends(_require_auth)])
    async def create_event(
        body: EventCreate,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        async def _do() -> dict[str, Any]:
            created, clashes = await cal_svc.create(
                title=body.title,
                description=body.description,
                timezone_name=body.timezone,
                start_at=body.start_at,
                end_at=body.end_at,
                recurrence=body.recurrence.model_dump(mode="json") if body.recurrence else None,
                exdates=body.exdates,
                overrides=body.overrides,
            )
            return {"event": created, "clash_hints": clashes}

        return await _idempotent(
            request,
            idempotency_key,
            body.model_dump(mode="json"),
            _do,
            status_code=status.HTTP_201_CREATED,
        )

    @app.get("/api/v1/events", tags=["4. Calendar"], summary="List events (expands recurrences)", dependencies=[Depends(_require_auth)])
    async def list_events(
        start: datetime | None = Query(default=None),
        end: datetime | None = Query(default=None),
    ) -> list[dict[str, Any]]:
        return await cal_svc.list_occurrences(range_start=start, range_end=end)

    @app.post("/api/v1/calendar/parse-date", tags=["4. Calendar"], summary="Parse natural-language date/time before saving", dependencies=[Depends(_require_auth)])
    async def parse_date_phrase(body: DateParseRequest) -> dict[str, Any]:
        return parse_natural_date(body.text, timezone_name=body.timezone)

    @app.patch("/api/v1/events/{event_id}", tags=["4. Calendar"], summary="Update event (version & clash hints)", dependencies=[Depends(_require_auth)])
    async def update_event(event_id: str, body: EventUpdate) -> dict[str, Any]:
        res, clashes = await cal_svc.update(
            event_id,
            expected_version=body.expected_version,
            title=body.title,
            description=body.description,
            timezone_name=body.timezone,
            start_at=body.start_at,
            end_at=body.end_at,
            exdates=body.exdates,
            overrides=body.overrides,
            recurrence=body.recurrence.model_dump(mode="json") if body.recurrence else None,
            edit_scope=body.edit_scope,
            occurrence_key=body.occurrence_key,
            on_conflict=body.on_conflict,
        )
        return {
            "record": res.record,
            "had_conflict": res.had_conflict,
            "conflicted_fields": res.conflicted_fields,
            "clash_hints": clashes,
        }

    @app.delete("/api/v1/events/{event_id}", tags=["4. Calendar"], summary="Soft-delete calendar event", dependencies=[Depends(_require_auth)])
    async def delete_event(event_id: str) -> dict[str, Any]:
        return await cal_svc.delete(event_id, changed_by="api")

    # ------------------------------------------------------------------
    # 5. Workspace Files
    # ------------------------------------------------------------------
    @app.get("/api/v1/files", tags=["5. Workspace Files"], summary="List files in workspace", dependencies=[Depends(_require_auth)])
    async def list_files(path: str = Query(default=".")) -> list[dict[str, object]]:
        safe = boundary.resolve_safe_path(path)
        await safety_svc.require(action="file:list", payload={"path": str(safe)})
        return file_svc.list_files(path)

    @app.get("/api/v1/files/content", tags=["5. Workspace Files"], summary="Read file (403 outside workspace)", dependencies=[Depends(_require_auth)])
    async def read_file(path: str = Query(min_length=1)) -> dict[str, str]:
        safe = boundary.resolve_safe_path(path)
        await safety_svc.require(action="file:read", payload={"path": str(safe)})
        return file_svc.read_text(path)

    @app.post("/api/v1/files", tags=["5. Workspace Files"], summary="Write file inside workspace", dependencies=[Depends(_require_auth)])
    async def write_file(body: FileWrite) -> dict[str, object]:
        safe = boundary.resolve_safe_path(body.path)
        await safety_svc.require(action="file:write", payload={"path": str(safe)})
        return file_svc.write_text(body.path, body.content)

    @app.delete("/api/v1/files", tags=["5. Workspace Files"], summary="Delete file inside workspace", dependencies=[Depends(_require_auth)])
    async def delete_file(path: str = Query(min_length=1)) -> dict[str, str]:
        safe = boundary.resolve_safe_path(path)
        await safety_svc.require(action="file:delete", payload={"path": str(safe)})
        return file_svc.delete_file(path)

    # ------------------------------------------------------------------
    # 6. M4 Jobs, Realtime & Cache
    # ------------------------------------------------------------------
    @app.get("/api/v1/stream/text", tags=["6. M4 Jobs, Realtime & Cache"], summary="Stream tokens bit-by-bit (SSE)", dependencies=[Depends(_require_auth)])
    async def stream_text(
        request: Request,
        prompt: str = Query(default="Lumora Beacon weekly update ready"),
        chunks: int = Query(default=6, ge=1, le=50),
        delay_ms: int = Query(default=20, ge=0, le=1000),
    ) -> StreamingResponse:
        sid = str(uuid.uuid4())
        words = prompt.split() or ["ready"]

        async def _events():
            progress_feed.publish("stream", sid, "started")
            for idx in range(chunks):
                if await request.is_disconnected():
                    progress_feed.publish("stream", sid, "stopped", detail={"chunk": idx})
                    return
                token = words[idx % len(words)]
                payload = {"stream_id": sid, "index": idx, "token": token, "done": idx == chunks - 1}
                yield f"data: {json.dumps(payload)}\n\n"
                if delay_ms:
                    await asyncio.sleep(delay_ms / 1000.0)
            progress_feed.publish("stream", sid, "completed")

        return StreamingResponse(_events(), media_type="text/event-stream")

    @app.websocket("/api/v1/ws/stream")
    async def ws_stream(websocket: WebSocket) -> None:
        expected = settings_manager.current.api_token
        token = websocket.query_params.get("token")
        auth_header = websocket.headers.get("authorization", "")
        if not token and auth_header.startswith("Bearer "):
            token = auth_header.removeprefix("Bearer ").strip()
        if not token or not secrets.compare_digest(token, expected):
            await websocket.close(code=4403)
            return

        await websocket.accept()
        try:
            msg = await websocket.receive_json()
            text_val = str(msg.get("prompt", "Lumora stream"))
            count = int(msg.get("chunks", 6))
            delay_s = float(msg.get("delay_ms", 20)) / 1000.0
            words = text_val.split() or ["ok"]
            for idx in range(count):
                try:
                    ctrl = await asyncio.wait_for(websocket.receive_json(), timeout=max(delay_s, 0.005))
                    if ctrl.get("action") == "stop":
                        await websocket.send_json({"stopped": True, "index": idx})
                        return
                except TimeoutError:
                    pass
                await websocket.send_json({"index": idx, "token": words[idx % len(words)], "done": idx == count - 1})
        except WebSocketDisconnect:
            return

    @app.get("/api/v1/feed/history", tags=["6. M4 Jobs, Realtime & Cache"], summary="View unified progress feed", dependencies=[Depends(_require_auth)])
    async def feed_history(limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
        return progress_feed.recent(limit=limit)

    @app.get("/api/v1/hooks", tags=["6. M4 Jobs, Realtime & Cache"], summary="View event hook log", dependencies=[Depends(_require_auth)])
    async def list_hooks(limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
        return await hook_bus.list_deliveries(limit=limit)

    @app.get("/api/v1/briefing", tags=["6. M4 Jobs, Realtime & Cache"], summary="Get cached daily briefing", dependencies=[Depends(_require_auth)])
    async def daily_briefing() -> dict[str, Any]:
        cached = await cache_svc.get("daily_briefing")
        if cached is not None:
            return {**cached, "cached": True}

        notes_page = await note_svc.list(limit=200)
        tasks_page = await task_svc.list(limit=200)
        notes = notes_page["items"]
        tasks = tasks_page["items"]
        events = await cal_svc.list_occurrences()
        summary = {
            "open_tasks": sum(1 for t in tasks if t["status"] in {"open", "in_progress"}),
            "total_notes": len(notes),
            "upcoming_events": len(events),
            "top_task": tasks[0]["title"] if tasks else None,
        }
        await cache_svc.set("daily_briefing", summary, namespace="briefing", ttl_seconds=300)
        return {**summary, "cached": False}

    @app.post("/api/v1/jobs", tags=["6. M4 Jobs, Realtime & Cache"], summary="Enqueue persistent background job", dependencies=[Depends(_require_auth)], status_code=status.HTTP_201_CREATED)
    async def enqueue_job(body: JobCreate) -> dict[str, Any]:
        return await jobs_svc.enqueue(
            body.job_type,
            body.payload,
            priority=body.priority,
            max_attempts=body.max_attempts,
            backoff_seconds=body.backoff_seconds,
        )

    # ------------------------------------------------------------------
    # 10. M8 Safety & Control
    # ------------------------------------------------------------------
    @app.post("/api/v1/safety/decide", tags=["10. M8 Safety & Control"], summary="Evaluate policy decision (supports dry-run)", dependencies=[Depends(_require_auth)])
    async def safety_decide(body: PolicyDecisionRequest) -> dict[str, Any]:
        return await safety_svc.decide(**body.model_dump())

    @app.get("/api/v1/safety/rules", tags=["10. M8 Safety & Control"], summary="List safety rules", dependencies=[Depends(_require_auth)])
    async def list_safety_rules(active_only: bool = Query(default=False)) -> list[dict[str, Any]]:
        return await safety_svc.list_rules(active_only=active_only)

    @app.post("/api/v1/safety/rules", tags=["10. M8 Safety & Control"], summary="Create safety rule", dependencies=[Depends(_require_auth)], status_code=status.HTTP_201_CREATED)
    async def create_safety_rule(body: PolicyRuleRequest) -> dict[str, Any]:
        return await safety_svc.set_rule(**body.model_dump())

    @app.post("/api/v1/safety/rules/check", tags=["10. M8 Safety & Control"], summary="Check a draft rule and test on a sample action", dependencies=[Depends(_require_auth)])
    async def check_safety_rule(body: PolicyRuleCheckRequest) -> dict[str, Any]:
        return safety_svc.check_rule(**body.model_dump())

    @app.patch("/api/v1/safety/rules/{rule_id}", tags=["10. M8 Safety & Control"], summary="Update safety rule", dependencies=[Depends(_require_auth)])
    async def update_safety_rule(rule_id: str, body: PolicyRuleUpdateRequest) -> dict[str, Any]:
        return await safety_svc.update_rule(rule_id, **body.model_dump(exclude_none=True))

    @app.delete("/api/v1/safety/rules/{rule_id}", tags=["10. M8 Safety & Control"], summary="Deactivate safety rule", dependencies=[Depends(_require_auth)])
    async def delete_safety_rule(rule_id: str) -> dict[str, Any]:
        return await safety_svc.delete_rule(rule_id)

    @app.get("/api/v1/safety/approvals", tags=["10. M8 Safety & Control"], summary="List approval requests (auto-expires stale ones)", dependencies=[Depends(_require_auth)])
    async def list_safety_approvals(status_filter: str | None = Query(default=None, alias="status"), limit: int = Query(default=100, ge=1, le=500)) -> list[dict[str, Any]]:
        return await safety_svc.list_approvals(status=status_filter, limit=limit)

    @app.post("/api/v1/safety/approvals/{approval_id}", tags=["10. M8 Safety & Control"], summary="Approve or deny a pending request", dependencies=[Depends(_require_auth)])
    async def decide_safety_approval(approval_id: str, body: ApprovalDecisionRequest) -> dict[str, Any]:
        return await safety_svc.decide_approval(approval_id, **body.model_dump())

    @app.get("/api/v1/safety/audit", tags=["10. M8 Safety & Control"], summary="Search and verify hash-chained audit log", dependencies=[Depends(_require_auth)])
    async def safety_audit(limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0), q: str = "") -> dict[str, Any]:
        return await safety_svc.audit(limit=limit, offset=offset, query=q)

    @app.get("/api/v1/safety/mode", tags=["10. M8 Safety & Control"], summary="Get persistent dry-run mode", dependencies=[Depends(_require_auth)])
    async def get_safety_mode() -> dict[str, Any]:
        return await safety_svc.mode()

    @app.put("/api/v1/safety/mode", tags=["10. M8 Safety & Control"], summary="Toggle persistent dry-run mode", dependencies=[Depends(_require_auth)])
    async def set_safety_mode(body: SafetyModeRequest) -> dict[str, Any]:
        return await safety_svc.mode(body.dry_run)

    @app.post("/api/v1/safety/private-data/reveal", tags=["10. M8 Safety & Control"], summary="Authorize revealing private data", dependencies=[Depends(_require_auth)])
    async def authorize_private_data_reveal(body: PolicyDecisionRequest) -> dict[str, Any]:
        result = await safety_svc.check(action="private_data:reveal", payload=body.payload)
        return {"authorized": result["executed"], "decision": result}

    @app.post("/api/v1/safety/redactions/scan", tags=["10. M8 Safety & Control"], summary="Scan & mask personal data, logging hidden items", dependencies=[Depends(_require_auth)])
    async def scan_redactions(body: RedactionScanRequest) -> dict[str, Any]:
        return await safety_svc.scan_and_redact(text_value=body.text, source=body.source)

    @app.get("/api/v1/safety/redactions", tags=["10. M8 Safety & Control"], summary="View what personal data was hidden", dependencies=[Depends(_require_auth)])
    async def list_redactions(status_filter: str | None = Query(default=None, alias="status"), limit: int = Query(default=100, ge=1, le=500)) -> list[dict[str, Any]]:
        return await safety_svc.list_redactions(status=status_filter, limit=limit)

    @app.post("/api/v1/safety/redactions/{redaction_id}/reveal", tags=["10. M8 Safety & Control"], summary="Undo hiding for a redaction when allowed", dependencies=[Depends(_require_auth)])
    async def reveal_redaction(redaction_id: str) -> dict[str, Any]:
        return await safety_svc.reveal_redaction(redaction_id)

    @app.get("/api/v1/safety/alerts", tags=["10. M8 Safety & Control"], summary="List safety, spend & file-access alerts", dependencies=[Depends(_require_auth)])
    async def safety_alerts(limit: int = Query(default=100, ge=1, le=500)) -> list[dict[str, Any]]:
        return await safety_svc.alerts(limit=limit)

    @app.post("/api/v1/safety/export", tags=["10. M8 Safety & Control"], summary="Export user data by scope", dependencies=[Depends(_require_auth)])
    async def export_data(body: DataScopeRequest) -> dict[str, Any]:
        return await safety_svc.export(scope=body.scope)

    @app.post("/api/v1/safety/erase", tags=["10. M8 Safety & Control"], summary="Preview or confirm erasing user data", dependencies=[Depends(_require_auth)])
    async def erase_data(body: DataScopeRequest) -> dict[str, Any]:
        return await safety_svc.erase(scope=body.scope, confirmation_token=body.confirmation_token)

    @app.get("/api/v1/jobs", tags=["6. M4 Jobs, Realtime & Cache"], summary="List background jobs", dependencies=[Depends(_require_auth)])
    async def list_jobs(status_filter: str | None = Query(default=None, alias="status")) -> list[dict[str, Any]]:
        return await jobs_svc.list_jobs(status=status_filter)

    @app.post("/api/v1/jobs/{job_id}/cancel", tags=["6. M4 Jobs, Realtime & Cache"], summary="Cancel a pending or running job", dependencies=[Depends(_require_auth)])
    async def cancel_job(job_id: str) -> dict[str, Any]:
        return await jobs_svc.cancel_job(job_id)

    @app.post("/api/v1/schedules", tags=["6. M4 Jobs, Realtime & Cache"], summary="Create timezone-aware schedule", dependencies=[Depends(_require_auth)], status_code=status.HTTP_201_CREATED)
    async def create_schedule(body: ScheduleCreate) -> dict[str, Any]:
        return await sched_svc.create_schedule(
            name=body.name,
            job_type=body.job_type,
            payload=body.payload,
            timezone_name=body.timezone,
            freq=body.freq,
            interval=body.interval,
            missed_policy=body.missed_policy,
            next_run_at=body.next_run_at,
        )

    @app.get("/api/v1/schedules", tags=["6. M4 Jobs, Realtime & Cache"], summary="List scheduled jobs", dependencies=[Depends(_require_auth)])
    async def list_schedules() -> list[dict[str, Any]]:
        return await sched_svc.list_schedules()

    @app.patch("/api/v1/schedules/{schedule_id}", tags=["6. M4 Jobs, Realtime & Cache"], summary="Update schedule settings", dependencies=[Depends(_require_auth)])
    async def update_schedule(schedule_id: str, body: ScheduleUpdate) -> dict[str, Any]:
        return await sched_svc.update_schedule(schedule_id, **body.model_dump(exclude_none=True))

    @app.post("/api/v1/uploads/init", tags=["6. M4 Jobs, Realtime & Cache"], summary="Start resumable upload", dependencies=[Depends(_require_auth)], status_code=status.HTTP_201_CREATED)
    async def init_upload(body: UploadInitRequest) -> dict[str, Any]:
        return await upload_svc.init_upload(
            filename=body.filename,
            total_bytes=body.total_bytes,
            target_rel_path=body.target_rel_path,
            declared_content_type=body.declared_content_type,
        )

    @app.get("/api/v1/uploads/{upload_id}", tags=["6. M4 Jobs, Realtime & Cache"], summary="Check upload progress", dependencies=[Depends(_require_auth)])
    async def get_upload(upload_id: str) -> dict[str, Any]:
        return await upload_svc.get_upload(upload_id)

    @app.put("/api/v1/uploads/{upload_id}/chunk", tags=["6. M4 Jobs, Realtime & Cache"], summary="Append upload chunk at offset", dependencies=[Depends(_require_auth)])
    async def upload_chunk(
        upload_id: str,
        request: Request,
        offset: int = Query(default=0, ge=0),
        text: str | None = Query(default=None, description="Optional UTF-8 chunk text for Swagger UI"),
    ) -> dict[str, Any]:
        raw = text.encode("utf-8") if text is not None else await request.body()
        return await upload_svc.append_chunk(upload_id, offset=offset, chunk=raw)

    @app.post("/api/v1/uploads/{upload_id}/finalize", tags=["6. M4 Jobs, Realtime & Cache"], summary="Verify safety & save upload", dependencies=[Depends(_require_auth)])
    async def finalize_upload(
        upload_id: str,
        auto_import: bool = Query(default=False),
    ) -> dict[str, Any]:
        info = await upload_svc.finalize_upload(upload_id)
        if auto_import:
            job = await jobs_svc.enqueue(
                "import_document",
                {"path": info["target_rel_path"], "upload_id": upload_id},
                priority=3,
            )
            return {**info, "import_job_id": job["id"]}
        return info

    @app.post("/api/v1/uploads/{upload_id}/cancel", tags=["6. M4 Jobs, Realtime & Cache"], summary="Cancel an unfinished upload", dependencies=[Depends(_require_auth)])
    async def cancel_upload(upload_id: str) -> dict[str, Any]:
        return await upload_svc.cancel_upload(upload_id)

    # ------------------------------------------------------------------
    # 7. M5 LLM Gateway
    # ------------------------------------------------------------------
    @app.get("/api/v1/llm/providers", tags=["7. M5 LLM Gateway"], summary="List providers & their models with pricing", dependencies=[Depends(_require_auth)])
    async def list_llm_providers() -> list[dict[str, Any]]:
        return await registry_svc.list_providers()

    @app.get("/api/v1/llm/models", tags=["7. M5 LLM Gateway"], summary="List registered models & prices", dependencies=[Depends(_require_auth)])
    async def list_llm_models() -> list[dict[str, Any]]:
        return await registry_svc.list_models()

    @app.post("/api/v1/llm/models", tags=["7. M5 LLM Gateway"], summary="Add a model to registry", dependencies=[Depends(_require_auth)])
    async def upsert_llm_model(body: LLMModelUpsert) -> dict[str, Any]:
        return await registry_svc.upsert_model(
            model_id=body.id,
            provider=body.provider,
            model_name=body.model_name,
            tier=body.tier,
            input_cost_per_1k=body.input_cost_per_1k,
            output_cost_per_1k=body.output_cost_per_1k,
            api_key_env_var=body.api_key_env_var,
            is_enabled=body.is_enabled,
        )

    @app.put("/api/v1/llm/models/{model_id}", tags=["7. M5 LLM Gateway"], summary="Update model pricing, tier, or enabled status", dependencies=[Depends(_require_auth)])
    async def update_llm_model(model_id: str, body: LLMModelUpdate) -> dict[str, Any]:
        return await registry_svc.update_model(
            model_id,
            provider=body.provider,
            model_name=body.model_name,
            tier=body.tier,
            input_cost_per_1k=body.input_cost_per_1k,
            output_cost_per_1k=body.output_cost_per_1k,
            api_key_env_var=body.api_key_env_var,
            is_enabled=body.is_enabled,
        )

    @app.put("/api/v1/llm/default-model", tags=["7. M5 LLM Gateway"], summary="Switch default model (validates & warns)", dependencies=[Depends(_require_auth)])
    async def set_default_llm_model(body: LLMDefaultModelRequest) -> dict[str, Any]:
        return await registry_svc.set_default_model(body.model_id)

    @app.patch("/api/v1/llm/settings", tags=["7. M5 LLM Gateway"], summary="Configure retries & fallbacks", dependencies=[Depends(_require_auth)])
    async def update_llm_settings(body: LLMSettingsPatch) -> dict[str, Any]:
        updates: dict[str, Any] = {}
        if body.llm_retry_count is not None:
            updates["llm_retry_count"] = body.llm_retry_count
        if body.llm_retry_backoff_seconds is not None:
            updates["llm_retry_backoff_seconds"] = body.llm_retry_backoff_seconds
        if body.llm_fallback_models is not None:
            updates["llm_fallback_models"] = tuple(body.llm_fallback_models)
        if body.llm_fallback_on is not None:
            updates["llm_fallback_on"] = tuple(body.llm_fallback_on)
        active = settings_manager.reload(updates) if updates else settings_manager.current
        return {
            "llm_default_model": active.llm_default_model,
            "llm_retry_count": active.llm_retry_count,
            "llm_retry_backoff_seconds": active.llm_retry_backoff_seconds,
            "llm_fallback_models": list(active.llm_fallback_models),
            "llm_fallback_on": list(active.llm_fallback_on),
        }

    @app.get("/api/v1/llm/usage", tags=["7. M5 LLM Gateway"], summary="List per-attempt LLM usage records", dependencies=[Depends(_require_auth)])
    async def list_llm_usage(limit: int = Query(default=50, ge=1, le=500)) -> list[dict[str, Any]]:
        return await gateway_svc.list_usage(limit=limit)

    @app.get("/api/v1/llm/usage/summary", tags=["7. M5 LLM Gateway"], summary="Get total LLM cost & token summary", dependencies=[Depends(_require_auth)])
    async def llm_usage_summary() -> dict[str, Any]:
        return await gateway_svc.usage_summary()

    # ------------------------------------------------------------------
    # 8. M5 Assistants
    # ------------------------------------------------------------------
    @app.post("/api/v1/assistants/chat", tags=["8. M5 Assistants"], summary="Chat with general, personalised, calendar, or task LangGraph assistant", dependencies=[Depends(_require_auth)])
    async def chat_with_assistant(body: AssistantChatRequest) -> dict[str, Any]:
        return await assistant_svc.chat(
            assistant_name=body.assistant,
            message=body.message,
            conversation_id=body.conversation_id,
            model_id=body.model_id,
            run_id=_REQUEST_ID.get() or None,
        )

    @app.post("/api/v1/assistants/chat/stream", tags=["8. M5 Assistants"], summary="Start a resumable live assistant-token stream", dependencies=[Depends(_require_auth)])
    async def stream_assistant_chat(body: AssistantChatRequest) -> StreamingResponse:
        stream_id = str(uuid.uuid4())
        run_id = _REQUEST_ID.get() or str(uuid.uuid4())
        stream: dict[str, Any] = {"events": [], "done": False, "task": None, "created_at": time.monotonic()}
        assistant_streams[stream_id] = stream

        async def emit_token(token: str) -> None:
            if token == "\u0000RESET\u0000":
                _append_stream_event(stream, "reset", {})
            else:
                _append_stream_event(stream, "token", {"token": token})

        async def produce() -> None:
            try:
                result = await assistant_svc.chat(
                    assistant_name=body.assistant,
                    message=body.message,
                    conversation_id=body.conversation_id,
                    model_id=body.model_id,
                    run_id=run_id,
                    on_token=emit_token,
                )
                _append_stream_event(stream, "completed", {"result": result})
            except asyncio.CancelledError:
                _append_stream_event(stream, "cancelled", {})
                raise
            except Exception as exc:
                _append_stream_event(
                    stream,
                    "failed",
                    {
                        "message": redact_sensitive_data(str(exc)).replace(
                            settings_manager.current.api_token, "[REDACTED]"
                        ),
                        "run_id": run_id,
                    },
                )
            finally:
                stream["done"] = True

        stream["task"] = asyncio.create_task(produce())

        async def events() -> Any:
            cursor = 0
            yield _stream_event(stream_id, cursor, "started", {"run_id": run_id})
            while not stream["done"] or cursor < len(stream["events"]):
                ready = [item for item in stream["events"] if item[0] > cursor]
                for next_cursor, event, data in ready:
                    cursor = next_cursor
                    yield _stream_event(stream_id, cursor, event, data)
                if not ready:
                    await asyncio.sleep(0.025)

        return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.get("/api/v1/assistants/streams/{stream_id}", tags=["8. M5 Assistants"], summary="Resume an assistant stream after a cursor", dependencies=[Depends(_require_auth)])
    async def resume_assistant_stream(stream_id: str, after: int = Query(default=0, ge=0)) -> StreamingResponse:
        stream = assistant_streams.get(stream_id)
        if stream is None:
            raise AssistantError(
                "Assistant stream was not found or expired.",
                code="stream_not_found",
                status_code=404,
            )

        async def events() -> Any:
            cursor = after
            while not stream["done"] or cursor < len(stream["events"]):
                ready = [item for item in stream["events"] if item[0] > cursor]
                for next_cursor, event, data in ready:
                    cursor = next_cursor
                    yield _stream_event(stream_id, cursor, event, data)
                if not ready:
                    await asyncio.sleep(0.025)

        return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.delete("/api/v1/assistants/streams/{stream_id}", tags=["8. M5 Assistants"], summary="Stop an active assistant stream", dependencies=[Depends(_require_auth)])
    async def stop_assistant_stream(stream_id: str) -> dict[str, Any]:
        stream = assistant_streams.get(stream_id)
        if stream is None:
            raise AssistantError(
                "Assistant stream was not found or expired.",
                code="stream_not_found",
                status_code=404,
            )
        task = stream.get("task")
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        return {"stream_id": stream_id, "status": "cancelled" if stream["done"] else "running"}

    @app.get("/api/v1/conversations/{conversation_id}", tags=["8. M5 Assistants"], summary="Read saved conversation history", dependencies=[Depends(_require_auth)])
    async def get_conversation(conversation_id: str) -> dict[str, Any]:
        return await repo.get_conversation(conversation_id)

    @app.get("/api/v1/memory-facts", tags=["8. M5 Assistants"], summary="List saved user preferences", dependencies=[Depends(_require_auth)])
    async def list_memory_facts(subject: str | None = Query(default=None)) -> list[dict[str, Any]]:
        return await repo.list_memory_facts(subject=subject)

    # ------------------------------------------------------------------
    # 9. M6 & M7 Prototype (Minimal RAG, Durable Workflow & Memory)
    # ------------------------------------------------------------------
    @app.post("/api/v1/rag/index", tags=["9. M6 & M7 Prototype"], summary="Incrementally index workspace documents", dependencies=[Depends(_require_auth)])
    async def rag_index(body: RagIndexRequest) -> dict[str, Any]:
        return await rag_svc.index_folder(body.folder, repair=body.repair)

    async def index_job(jid: str, payload: dict[str, Any], step: Any) -> dict[str, Any]:
        if not await step(jid, 0):
            return {"cancelled": True}
        result = await rag_svc.index_folder(payload["folder"], repair=payload.get("repair", False))
        await step(jid, 100)
        return result

    jobs_svc.register_handler("rag_index", index_job)

    @app.post("/api/v1/rag/index/jobs", dependencies=[Depends(_require_auth)])
    async def rag_index_job(body: RagIndexRequest) -> dict[str, Any]:
        boundary.resolve_safe_path(body.folder)
        return await jobs_svc.enqueue("rag_index", body.model_dump())

    @app.put("/api/v1/rag/quality", dependencies=[Depends(_require_auth)])
    async def save_quality(body: RagQualitySet) -> dict[str, Any]:
        return await rag_svc.quality("save", body.model_dump())

    @app.get("/api/v1/rag/quality", dependencies=[Depends(_require_auth)])
    async def get_quality() -> dict[str, Any]:
        return await rag_svc.quality("get")

    @app.post("/api/v1/rag/quality/run", dependencies=[Depends(_require_auth)])
    async def run_quality(top_k: int = Query(default=4, ge=1, le=20)) -> dict[str, Any]:
        return await rag_svc.evaluate(top_k)

    @app.get("/api/v1/rag/quality/runs", dependencies=[Depends(_require_auth)])
    async def quality_runs() -> dict[str, Any]:
        return await rag_svc.quality("runs")

    @app.post("/api/v1/rag/ask", tags=["9. M6 & M7 Prototype"], summary="Ask a cited question over indexed documents", dependencies=[Depends(_require_auth)])
    async def rag_ask(body: RagAskRequest) -> dict[str, Any]:
        return await rag_svc.ask(body.question, top_k=body.top_k, model_id=body.model_id)

    @app.post("/api/v1/workflows/meeting-analyze", tags=["9. M6 & M7 Prototype"], summary="Run durable LangGraph meeting notes analyzer", dependencies=[Depends(_require_auth)])
    async def analyze_meeting(body: MeetingAnalyzeRequest) -> dict[str, Any]:
        if (body.transcript is None) == (body.transcript_path is None):
            raise ValueError("Provide exactly one of transcript or transcript_path.")
        transcript = body.transcript if body.transcript is not None else file_svc.read_text(body.transcript_path)["content"]
        if not transcript.strip() or len(transcript) > 20000:
            raise ValueError("Transcript must contain 1 to 20000 characters.")
        return await meeting_runs.start(
            transcript=transcript, thread_id=body.thread_id, model_id=body.model_id
        )

    @app.get("/api/v1/meetings", dependencies=[Depends(_require_auth)])
    async def list_meetings(limit: int = Query(default=50, ge=1, le=200),
                            offset: int = Query(default=0, ge=0)) -> list[dict[str, Any]]:
        return await meeting_runs.list(limit, offset)

    @app.get("/api/v1/meetings/trends", dependencies=[Depends(_require_auth)])
    async def meeting_trends() -> dict[str, Any]:
        return await meeting_runs.trends()

    @app.get("/api/v1/meetings/{run_id}", dependencies=[Depends(_require_auth)])
    async def get_meeting(run_id: str) -> dict[str, Any]:
        return await meeting_runs.get(run_id)

    @app.post("/api/v1/workflows/runs/{run_id}/resume", dependencies=[Depends(_require_auth)])
    async def resume_meeting(run_id: str) -> dict[str, Any]:
        return await meeting_runs.resume(run_id)

    @app.post("/api/v1/workflows/runs/{run_id}/replay", dependencies=[Depends(_require_auth)])
    async def replay_meeting(run_id: str, body: MeetingReplayRequest) -> dict[str, Any]:
        return await meeting_runs.replay(run_id, **body.model_dump(exclude_none=True))

    @app.post("/api/v1/workflows/runs/{run_id}/branch", dependencies=[Depends(_require_auth)])
    async def branch_meeting(run_id: str, body: MeetingReplayRequest) -> dict[str, Any]:
        if body.checkpoint_id is None:
            raise ValueError("A branch requires a source checkpoint_id.")
        return await meeting_runs.replay(run_id, **body.model_dump(exclude_none=True))

    @app.get("/api/v1/workflows/compare", dependencies=[Depends(_require_auth)])
    async def compare_meetings(left: str, right: str) -> dict[str, Any]:
        return await meeting_runs.compare(left, right)

    @app.post("/api/v1/drafts/{kind}", dependencies=[Depends(_require_auth)])
    async def create_draft(kind: str, body: DraftCreateRequest) -> dict[str, Any]:
        if kind not in {"email", "presentation"}:
            raise AssistantError("Draft type must be email or presentation.", code="invalid_draft_type", status_code=422)
        return await draft_svc.create(kind, body.brief, body.model_id)

    @app.get("/api/v1/drafts", dependencies=[Depends(_require_auth)])
    async def list_drafts(limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
        return await draft_svc.list(limit)

    @app.get("/api/v1/drafts/{draft_id}", dependencies=[Depends(_require_auth)])
    async def get_draft(draft_id: str) -> dict[str, Any]:
        return await draft_svc.get(draft_id)

    @app.get("/api/v1/drafts/{draft_id}/download", dependencies=[Depends(_require_auth)])
    async def download_draft(draft_id: str) -> Response:
        draft = await draft_svc.get(draft_id)
        return Response(draft["html"], media_type="text/html", headers={
            "Content-Disposition": f'attachment; filename="{draft["id"]}.html"',
            "Content-Security-Policy": "sandbox; default-src 'none'; style-src 'unsafe-inline'",
            "X-Content-Type-Options": "nosniff",
        })

    @app.get("/api/v1/workflows/runs/{thread_id}", tags=["9. M6 & M7 Prototype"], summary="Inspect persisted LangGraph workflow checkpoints", dependencies=[Depends(_require_auth)])
    async def inspect_workflow_run(thread_id: str) -> dict[str, Any]:
        return await meeting_svc.get_run_history(thread_id)

    @app.post("/api/v1/memory-facts", tags=["9. M6 & M7 Prototype"], summary="Save long-term memory fact (dedupes & flags conflicts)", dependencies=[Depends(_require_auth)], status_code=status.HTTP_201_CREATED)
    async def save_memory_fact(body: MemoryFactCreate) -> dict[str, Any]:
        return await memory_svc.remember(
            subject=body.subject,
            fact_text=body.fact_text,
            source=body.source,
            confidence=body.confidence,
        )

    @app.get("/api/v1/memory-facts/search", dependencies=[Depends(_require_auth)])
    async def search_memory_facts(q: str = Query(default="", max_length=250),
                                  limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
        return await memory_svc.search(q, limit=limit)

    @app.patch("/api/v1/memory-facts/{fact_id}", dependencies=[Depends(_require_auth)])
    async def edit_memory_fact(fact_id: str, body: MemoryFactUpdate) -> dict[str, Any]:
        return await memory_svc.edit(fact_id, **body.model_dump(exclude_none=True))

    @app.get("/api/v1/memory-facts/{fact_id}/why", tags=["9. M6 & M7 Prototype"], summary="Explain provenance & confidence of a memory fact", dependencies=[Depends(_require_auth)])
    async def explain_memory_fact(fact_id: str) -> dict[str, Any]:
        return await memory_svc.explain(fact_id)

    @app.get("/api/v1/memory-facts/{fact_id}/history", dependencies=[Depends(_require_auth)])
    async def memory_history(fact_id: str) -> dict[str, Any]:
        return await memory_svc.history(fact_id)

    @app.delete("/api/v1/memory-facts/{fact_id}", tags=["9. M6 & M7 Prototype"], summary="Forget a saved memory fact", dependencies=[Depends(_require_auth)])
    async def forget_memory_fact(fact_id: str) -> dict[str, Any]:
        return await memory_svc.forget(fact_id)

    # ------------------------------------------------------------------
    # 11. M9 Routing, Custom Assistants, Plugins & Workflow Builder
    # ------------------------------------------------------------------
    @app.post("/api/v1/router/dispatch", tags=["11. M9 Routing & Workflows"], summary="Route a message to the right assistant(s)", dependencies=[Depends(_require_auth)])
    async def router_dispatch(body: RouteDispatchRequest) -> dict[str, Any]:
        decision = await routing_svc.route(body.message)
        if body.execute and not decision["none_fits"]:
            responses: list[dict[str, Any]] = []
            for item in decision["candidates"]:
                if item["kind"] == "builtin" and item["assistant"] in decision["handled_by"]:
                    responses.append(await assistant_svc.chat(
                        assistant_name=item["assistant"],
                        message=body.message,
                        conversation_id=body.conversation_id,
                        model_id=body.model_id,
                        run_id=_REQUEST_ID.get() or None,
                    ))
            decision["responses"] = responses
        return decision

    @app.post("/api/v1/router/feedback", tags=["11. M9 Routing & Workflows"], summary="Record 'wrong assistant' routing feedback", dependencies=[Depends(_require_auth)], status_code=status.HTTP_201_CREATED)
    async def router_feedback(body: RouteFeedbackRequest) -> dict[str, Any]:
        return await routing_svc.record_feedback(**body.model_dump())

    @app.get("/api/v1/router/feedback", tags=["11. M9 Routing & Workflows"], summary="List routing feedback records", dependencies=[Depends(_require_auth)])
    async def list_router_feedback(limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
        return await routing_svc.list_feedback(limit=limit)

    @app.get("/api/v1/assistants/custom", tags=["11. M9 Routing & Workflows"], summary="List custom assistants", dependencies=[Depends(_require_auth)])
    async def list_custom_assistants() -> list[dict[str, Any]]:
        return await routing_svc.list_custom_assistants()

    @app.post("/api/v1/assistants/custom", tags=["11. M9 Routing & Workflows"], summary="Create a custom assistant with permissions", dependencies=[Depends(_require_auth)], status_code=status.HTTP_201_CREATED)
    async def create_custom_assistant(body: CustomAssistantCreate) -> dict[str, Any]:
        return await routing_svc.create_custom_assistant(**body.model_dump())

    @app.patch("/api/v1/assistants/custom/{assistant_id}", tags=["11. M9 Routing & Workflows"], summary="Update a custom assistant", dependencies=[Depends(_require_auth)])
    async def update_custom_assistant(assistant_id: str, body: CustomAssistantUpdate) -> dict[str, Any]:
        return await routing_svc.update_custom_assistant(assistant_id, **body.model_dump(exclude_unset=True))

    @app.delete("/api/v1/assistants/custom/{assistant_id}", tags=["11. M9 Routing & Workflows"], summary="Delete a custom assistant", dependencies=[Depends(_require_auth)])
    async def delete_custom_assistant(assistant_id: str) -> dict[str, Any]:
        return await routing_svc.delete_custom_assistant(assistant_id)

    @app.get("/api/v1/plugins", tags=["11. M9 Routing & Workflows"], summary="List registered plug-ins and permissions", dependencies=[Depends(_require_auth)])
    async def list_plugins() -> list[dict[str, Any]]:
        return await routing_svc.list_plugins()

    @app.post("/api/v1/plugins", tags=["11. M9 Routing & Workflows"], summary="Register a plug-in/tool with explicit permissions", dependencies=[Depends(_require_auth)], status_code=status.HTTP_201_CREATED)
    async def create_plugin(body: PluginCreate) -> dict[str, Any]:
        return await routing_svc.create_plugin(**body.model_dump())

    @app.patch("/api/v1/plugins/{plugin_id}", tags=["11. M9 Routing & Workflows"], summary="Update a plug-in/tool", dependencies=[Depends(_require_auth)])
    async def update_plugin(plugin_id: str, body: PluginUpdate) -> dict[str, Any]:
        return await routing_svc.update_plugin(plugin_id, **body.model_dump(exclude_unset=True))

    @app.delete("/api/v1/plugins/{plugin_id}", tags=["11. M9 Routing & Workflows"], summary="Delete a plug-in/tool", dependencies=[Depends(_require_auth)])
    async def delete_plugin(plugin_id: str) -> dict[str, Any]:
        return await routing_svc.delete_plugin(plugin_id)

    @app.get("/api/v1/workflows", tags=["11. M9 Routing & Workflows"], summary="List saved builder workflows", dependencies=[Depends(_require_auth)])
    async def list_builder_workflows() -> list[dict[str, Any]]:
        return await builder_svc.list_workflows()

    @app.post("/api/v1/workflows", tags=["11. M9 Routing & Workflows"], summary="Create and validate a builder workflow", dependencies=[Depends(_require_auth)], status_code=status.HTTP_201_CREATED)
    async def create_builder_workflow(body: WorkflowCreateRequest) -> dict[str, Any]:
        return await builder_svc.create_workflow(**body.model_dump())

    @app.post("/api/v1/workflows/triggers/fire", tags=["11. M9 Routing & Workflows"], summary="Fire workflows matching a trigger event", dependencies=[Depends(_require_auth)])
    async def fire_workflow_trigger(body: WorkflowTriggerFireRequest) -> list[dict[str, Any]]:
        return await builder_svc.fire_trigger(body.trigger_type, body.payload, dry_run=body.dry_run)

    @app.delete("/api/v1/workflows/triggers/{trigger_id}", tags=["11. M9 Routing & Workflows"], summary="Delete a workflow trigger", dependencies=[Depends(_require_auth)])
    async def delete_workflow_trigger(trigger_id: str) -> dict[str, Any]:
        return await builder_svc.delete_trigger(trigger_id)

    @app.get("/api/v1/workflows/builder-runs/{run_id}", tags=["11. M9 Routing & Workflows"], summary="Get a builder workflow run record", dependencies=[Depends(_require_auth)])
    async def get_builder_run(run_id: str) -> dict[str, Any]:
        return await builder_svc.get_run(run_id)

    @app.get("/api/v1/workflows/{workflow_id}", tags=["11. M9 Routing & Workflows"], summary="Get a builder workflow", dependencies=[Depends(_require_auth)])
    async def get_builder_workflow(workflow_id: str) -> dict[str, Any]:
        return await builder_svc.get_workflow(workflow_id)

    @app.put("/api/v1/workflows/{workflow_id}", tags=["11. M9 Routing & Workflows"], summary="Update workflow and save a new version", dependencies=[Depends(_require_auth)])
    async def update_builder_workflow(workflow_id: str, body: WorkflowUpdateRequest) -> dict[str, Any]:
        return await builder_svc.update_workflow(workflow_id, **body.model_dump())

    @app.post("/api/v1/workflows/{workflow_id}/validate", tags=["11. M9 Routing & Workflows"], summary="Validate workflow steps & edges (points to exact step)", dependencies=[Depends(_require_auth)])
    async def validate_builder_workflow(workflow_id: str, definition: dict[str, Any] | None = None) -> dict[str, Any]:
        return await builder_svc.validate_workflow(workflow_id, definition=definition)

    @app.get("/api/v1/workflows/{workflow_id}/versions", tags=["11. M9 Routing & Workflows"], summary="List saved workflow versions", dependencies=[Depends(_require_auth)])
    async def list_workflow_versions(workflow_id: str) -> list[dict[str, Any]]:
        return await builder_svc.list_versions(workflow_id)

    @app.get("/api/v1/workflows/{workflow_id}/versions/compare", tags=["11. M9 Routing & Workflows"], summary="Compare two workflow versions", dependencies=[Depends(_require_auth)])
    async def compare_workflow_versions(workflow_id: str, left: int = Query(ge=1), right: int = Query(ge=1)) -> dict[str, Any]:
        return await builder_svc.compare_versions(workflow_id, left, right)

    @app.post("/api/v1/workflows/{workflow_id}/versions/{version}/restore", tags=["11. M9 Routing & Workflows"], summary="Restore a previous workflow version", dependencies=[Depends(_require_auth)])
    async def restore_workflow_version(workflow_id: str, version: int) -> dict[str, Any]:
        return await builder_svc.restore_version(workflow_id, version)

    @app.post("/api/v1/workflows/{workflow_id}/simulate", tags=["11. M9 Routing & Workflows"], summary="Simulate workflow in dry-run mode", dependencies=[Depends(_require_auth)])
    async def simulate_builder_workflow(workflow_id: str, body: WorkflowRunRequest) -> dict[str, Any]:
        return await builder_svc.execute(workflow_id, input_data=body.input, dry_run=True, trigger_source="simulate")

    @app.post("/api/v1/workflows/{workflow_id}/run", tags=["11. M9 Routing & Workflows"], summary="Execute workflow with compensation on failure", dependencies=[Depends(_require_auth)])
    async def run_builder_workflow(workflow_id: str, body: WorkflowRunRequest) -> dict[str, Any]:
        return await builder_svc.execute(workflow_id, input_data=body.input, dry_run=False, trigger_source="manual")

    @app.get("/api/v1/workflows/{workflow_id}/runs", tags=["11. M9 Routing & Workflows"], summary="List workflow run history", dependencies=[Depends(_require_auth)])
    async def list_builder_runs(workflow_id: str, limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
        return await builder_svc.list_runs(workflow_id, limit=limit)

    @app.get("/api/v1/workflows/{workflow_id}/triggers", tags=["11. M9 Routing & Workflows"], summary="List triggers for a workflow", dependencies=[Depends(_require_auth)])
    async def list_workflow_triggers(workflow_id: str) -> list[dict[str, Any]]:
        return await builder_svc.list_triggers(workflow_id)

    @app.post("/api/v1/workflows/{workflow_id}/triggers", tags=["11. M9 Routing & Workflows"], summary="Add a trigger to a workflow", dependencies=[Depends(_require_auth)], status_code=status.HTTP_201_CREATED)
    async def create_workflow_trigger(workflow_id: str, body: WorkflowTriggerCreate) -> dict[str, Any]:
        return await builder_svc.add_trigger(workflow_id, **body.model_dump())

    # ------------------------------------------------------------------
    # 12. M10 Monitoring, Quality & Shipping
    # ------------------------------------------------------------------
    @app.get("/api/v1/monitoring/runs", tags=["12. M10 Monitoring & Quality"], summary="List recent runs (no private data)", dependencies=[Depends(_require_auth)])
    async def list_monitoring_runs(limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
        return await monitoring_svc.list_runs(limit=limit)

    @app.get("/api/v1/monitoring/runs/{run_id}", tags=["12. M10 Monitoring & Quality"], summary="Look up run by ID without private data", dependencies=[Depends(_require_auth)])
    async def lookup_monitoring_run(run_id: str) -> dict[str, Any]:
        return await monitoring_svc.lookup_run(run_id)

    @app.get("/api/v1/monitoring/usage/report", tags=["12. M10 Monitoring & Quality"], summary="Usage & cost report with honest 30-day forecast", dependencies=[Depends(_require_auth)])
    async def monitoring_usage_report(days: int = Query(default=30, ge=1, le=365)) -> dict[str, Any]:
        return await monitoring_svc.usage_report(days=days)

    @app.get("/api/v1/monitoring/usage/budget-simulation", tags=["12. M10 Monitoring & Quality"], summary="Simulate 'what if my budget is X'", dependencies=[Depends(_require_auth)])
    async def monitoring_budget_sim(budget_usd: float = Query(ge=0.0), days: int = Query(default=30, ge=1, le=365)) -> dict[str, Any]:
        return await monitoring_svc.budget_simulation(budget_usd=budget_usd, days=days)

    @app.post("/api/v1/monitoring/quality/results", tags=["12. M10 Monitoring & Quality"], summary="Record an evaluation score for a request type & prompt version", dependencies=[Depends(_require_auth)], status_code=status.HTTP_201_CREATED)
    async def record_quality_result(body: QualityEvalCreateRequest) -> dict[str, Any]:
        return await monitoring_svc.record_quality_result(**body.model_dump())

    @app.get("/api/v1/monitoring/quality/summary", tags=["12. M10 Monitoring & Quality"], summary="Quality scores grouped by request type & prompt version", dependencies=[Depends(_require_auth)])
    async def quality_summary() -> list[dict[str, Any]]:
        return await monitoring_svc.quality_summary()

    @app.get("/api/v1/monitoring/quality/compare", tags=["12. M10 Monitoring & Quality"], summary="Compare two prompt versions (real vs noise)", dependencies=[Depends(_require_auth)])
    async def compare_prompts(
        request_type: str = Query(min_length=1),
        left: str = Query(min_length=1),
        right: str = Query(min_length=1),
    ) -> dict[str, Any]:
        return await monitoring_svc.compare_prompts(request_type=request_type, left_version=left, right_version=right)

    @app.get("/api/v1/monitoring/crash-reports/settings", tags=["12. M10 Monitoring & Quality"], summary="Get opt-in crash report setting (off by default)", dependencies=[Depends(_require_auth)])
    async def get_crash_report_settings() -> dict[str, Any]:
        return await monitoring_svc.crash_report_settings()

    @app.put("/api/v1/monitoring/crash-reports/settings", tags=["12. M10 Monitoring & Quality"], summary="Enable or disable opt-in crash reports", dependencies=[Depends(_require_auth)])
    async def set_crash_report_settings(body: CrashReportSettingsRequest) -> dict[str, Any]:
        return await monitoring_svc.crash_report_settings(enabled=body.enabled)

    @app.get("/api/v1/monitoring/crash-reports/preview", tags=["12. M10 Monitoring & Quality"], summary="Preview exactly what a crash report would send", dependencies=[Depends(_require_auth)])
    async def preview_crash_report() -> dict[str, Any]:
        return await monitoring_svc.crash_report_preview()

    # Optional single-build SPA serving once the React frontend is built into ../frontend/dist
    dist_dir = Path(__file__).resolve().parents[4] / "frontend" / "dist"
    if dist_dir.is_dir() and (dist_dir / "index.html").is_file():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa(full_path: str) -> Response:
            if full_path.startswith("api/") or full_path in {"docs", "redoc", "openapi.json"}:
                return _error_json(status.HTTP_404_NOT_FOUND, "not_found", "Endpoint not found.")
            candidate = (dist_dir / full_path).resolve()
            if full_path and candidate.is_file() and candidate.is_relative_to(dist_dir.resolve()):
                return FileResponse(str(candidate))
            return FileResponse(str(dist_dir / "index.html"))

    # Allow local Vite dev/preview servers to call this local-only backend with Bearer auth.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
        ],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    return app
