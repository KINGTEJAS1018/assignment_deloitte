"""FastAPI local HTTP API (v1) wired to M1 observability, M2 async DB, and M3 services."""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import time
import uuid
from collections import deque
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, Query, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from assistant.api.schemas import (
    AssistantChatRequest,
    EventCreate,
    EventUpdate,
    FileWrite,
    JobCreate,
    LLMDefaultModelRequest,
    LLMModelUpsert,
    LLMSettingsPatch,
    NoteCreate,
    NoteUpdate,
    ScheduleCreate,
    ScheduleTickRequest,
    TaskCreate,
    TaskUpdate,
    UploadInitRequest,
)
from assistant.config import SettingsManager
from assistant.db.migrations import current_revision
from assistant.db.repositories import AssistantRepository
from assistant.db.seed import load_lumora_seed_data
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
from assistant.services import (
    CalendarService,
    EventHookBus,
    FileService,
    NoteService,
    TaskService,
    WorkspaceBoundary,
)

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
    {"name": "1. System & Evaluator", "description": "Health, M1–M4 config/observability status, seed loader & retention."},
    {"name": "2. Tasks", "description": "Task CRUD with Idempotency-Key replay, optimistic versions & hooks."},
    {"name": "3. Notes & FTS5 Search", "description": "Notes CRUD, git-style conflict merge, history, restore & FTS5 search."},
    {"name": "4. Calendar Events", "description": "Timezone-aware events, DST recurrence, exceptions & clash hints."},
    {"name": "5. Workspace Files", "description": "File operations strictly confined to allowed workspace folders."},
    {"name": "6. Hooks & Briefing Cache", "description": "Event hook audit log & invalidation-safe daily briefing cache."},
    {"name": "7. M4 Streaming & Live Feed", "description": "SSE / WebSocket bit-by-bit streaming with cancel & unified live feed."},
    {"name": "8. M4 Jobs & Schedules", "description": "SQLite persistent priority queue, retries/dead-letter & missed-job schedules."},
    {"name": "9. M4 Resumable Uploads", "description": "Chunked resumable uploads with safety verification & import cancel."},
    {"name": "10. M5 LLM Gateway & Usage", "description": "Model registry, default validation/warnings, retry/fallback config, per-call & total cost."},
    {"name": "11. M5 Assistants & Chats", "description": "First 4 LangGraph assistants (general, personalised, calendar, task), conversations & memory facts."},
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
    lifespan: Any = None,
) -> FastAPI:
    """Create the FastAPI application with M1-M5 layers wired cleanly."""
    app = FastAPI(
        title="Local Desktop Assistant API (Milestones 1–5)",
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
    assistant_svc = orchestrator or AssistantOrchestrator(
        gateway_svc, repo, cal_svc, task_svc, note_svc
    )
    active_streams: dict[str, bool] = {}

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
    # 1. System & Evaluator
    # ------------------------------------------------------------------
    @app.get("/api/v1/health", tags=["1. System & Evaluator"], summary="Health check (no auth required)")
    async def health() -> dict[str, str]:
        return {"status": "ok", "api_version": "v1"}

    @app.get("/api/v1/system/info", tags=["1. System & Evaluator"], summary="Inspect M1–M5 status, Alembic revision & recent runs", dependencies=[Depends(_require_auth)])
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

    @app.post("/api/v1/seed", tags=["1. System & Evaluator"], summary="Load Lumora Systems sample seed data (idempotent)", dependencies=[Depends(_require_auth)])
    async def seed_data() -> dict[str, int]:
        return await load_lumora_seed_data(repo)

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

    @app.get("/api/v1/tasks", tags=["2. Tasks"], summary="List tasks (optional status filter)", dependencies=[Depends(_require_auth)])
    async def list_tasks(status_filter: str | None = Query(default=None, alias="status")) -> list[dict[str, Any]]:
        return await task_svc.list(status=status_filter)

    @app.get("/api/v1/tasks/{task_id}", tags=["2. Tasks"], summary="Get task by ID", dependencies=[Depends(_require_auth)])
    async def get_task(task_id: str) -> dict[str, Any]:
        return await task_svc.get(task_id)

    @app.patch("/api/v1/tasks/{task_id}", tags=["2. Tasks"], summary="Update task (optimistic expected_version + conflict merge)", dependencies=[Depends(_require_auth)])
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

    # ------------------------------------------------------------------
    # 3. Notes & FTS5 Search
    # ------------------------------------------------------------------
    @app.post("/api/v1/notes", tags=["3. Notes & FTS5 Search"], summary="Create note", dependencies=[Depends(_require_auth)])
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

    @app.get("/api/v1/notes", tags=["3. Notes & FTS5 Search"], summary="List active notes", dependencies=[Depends(_require_auth)])
    async def list_notes() -> list[dict[str, Any]]:
        return await note_svc.list()

    @app.get("/api/v1/notes/{note_id}", tags=["3. Notes & FTS5 Search"], summary="Get note by ID", dependencies=[Depends(_require_auth)])
    async def get_note(note_id: str) -> dict[str, Any]:
        return await note_svc.get(note_id)

    @app.patch("/api/v1/notes/{note_id}", tags=["3. Notes & FTS5 Search"], summary="Update note (3-way git-style merge on stale expected_version)", dependencies=[Depends(_require_auth)])
    async def update_note(note_id: str, body: NoteUpdate) -> dict[str, Any]:
        res = await note_svc.update(note_id, **body.model_dump(), changed_by="api")
        return {
            "record": res.record,
            "had_conflict": res.had_conflict,
            "conflicted_fields": res.conflicted_fields,
        }

    @app.delete("/api/v1/notes/{note_id}", tags=["3. Notes & FTS5 Search"], summary="Soft-delete note", dependencies=[Depends(_require_auth)])
    async def delete_note(note_id: str) -> dict[str, Any]:
        return await note_svc.delete(note_id, changed_by="api")

    @app.post("/api/v1/notes/{note_id}/restore", tags=["3. Notes & FTS5 Search"], summary="Restore soft-deleted note", dependencies=[Depends(_require_auth)])
    async def restore_deleted_note(note_id: str) -> dict[str, Any]:
        return await note_svc.restore(note_id, changed_by="api")

    @app.get("/api/v1/notes/{note_id}/history", tags=["3. Notes & FTS5 Search"], summary="View full note version history", dependencies=[Depends(_require_auth)])
    async def note_history(note_id: str) -> list[dict[str, Any]]:
        return await note_svc.history(note_id)

    @app.post("/api/v1/notes/{note_id}/restore/{target_version}", tags=["3. Notes & FTS5 Search"], summary="Restore note to earlier version", dependencies=[Depends(_require_auth)])
    async def restore_note_version(note_id: str, target_version: int) -> dict[str, Any]:
        return await note_svc.restore_version(note_id, target_version, changed_by="api")

    @app.get("/api/v1/search", tags=["3. Notes & FTS5 Search"], summary="Full-text search (FTS5) across notes, tasks & messages", dependencies=[Depends(_require_auth)])
    async def search(
        q: str = Query(min_length=1), limit: int = Query(default=20, ge=1, le=100)
    ) -> list[dict[str, Any]]:
        return await note_svc.search(q, limit=limit)

    # ------------------------------------------------------------------
    # 4. Calendar Events
    # ------------------------------------------------------------------
    @app.post("/api/v1/events", tags=["4. Calendar Events"], summary="Create event (one-off or recurring with clash hints)", dependencies=[Depends(_require_auth)])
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

    @app.get("/api/v1/events", tags=["4. Calendar Events"], summary="List events (expands recurrences in [start, end])", dependencies=[Depends(_require_auth)])
    async def list_events(
        start: datetime | None = Query(default=None),
        end: datetime | None = Query(default=None),
    ) -> list[dict[str, Any]]:
        return await cal_svc.list_occurrences(range_start=start, range_end=end)

    @app.patch("/api/v1/events/{event_id}", tags=["4. Calendar Events"], summary="Update event (optimistic version & clash hints)", dependencies=[Depends(_require_auth)])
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
            on_conflict=body.on_conflict,
        )
        return {
            "record": res.record,
            "had_conflict": res.had_conflict,
            "conflicted_fields": res.conflicted_fields,
            "clash_hints": clashes,
        }

    # ------------------------------------------------------------------
    # 5. Workspace Files
    # ------------------------------------------------------------------
    @app.get("/api/v1/files", tags=["5. Workspace Files"], summary="List files in allowed workspace", dependencies=[Depends(_require_auth)])
    async def list_files(path: str = Query(default=".")) -> list[dict[str, object]]:
        return file_svc.list_files(path)

    @app.get("/api/v1/files/content", tags=["5. Workspace Files"], summary="Read file (403 outside workspace)", dependencies=[Depends(_require_auth)])
    async def read_file(path: str = Query(min_length=1)) -> dict[str, str]:
        return file_svc.read_text(path)

    @app.post("/api/v1/files", tags=["5. Workspace Files"], summary="Write file inside allowed workspace", dependencies=[Depends(_require_auth)])
    async def write_file(body: FileWrite) -> dict[str, object]:
        return file_svc.write_text(body.path, body.content)

    @app.delete("/api/v1/files", tags=["5. Workspace Files"], summary="Delete file inside allowed workspace", dependencies=[Depends(_require_auth)])
    async def delete_file(path: str = Query(min_length=1)) -> dict[str, str]:
        return file_svc.delete_file(path)

    # ------------------------------------------------------------------
    # 6. Hooks, Briefing Cache & Retention
    # ------------------------------------------------------------------
    @app.get("/api/v1/hooks", tags=["6. Hooks & Briefing Cache"], summary="View event hook delivery log", dependencies=[Depends(_require_auth)])
    async def list_hooks(limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
        return await hook_bus.list_deliveries(limit=limit)

    @app.get("/api/v1/retention/preview", tags=["1. System & Evaluator"], summary="Preview plain-English TTL rules & expiring items", dependencies=[Depends(_require_auth)])
    async def retention_preview(within_days: int = Query(default=30, ge=1, le=3650)) -> dict[str, Any]:
        return {
            "rules": repo.retention.describe(),
            "expiring": await repo.preview_expiring(within_days=within_days),
        }

    @app.post("/api/v1/retention/purge", tags=["1. System & Evaluator"], summary="Purge expired & past-grace soft-deleted records", dependencies=[Depends(_require_auth)])
    async def retention_purge() -> dict[str, int]:
        return await repo.purge_expired()

    # ------------------------------------------------------------------
    # 7. M4 Streaming & Live Feed
    # ------------------------------------------------------------------
    @app.get("/api/v1/stream/text", tags=["7. M4 Streaming & Live Feed"], summary="Stream tokens bit-by-bit (SSE)", dependencies=[Depends(_require_auth)])
    async def stream_text(
        request: Request,
        prompt: str = Query(default="Lumora Beacon weekly update ready"),
        chunks: int = Query(default=6, ge=1, le=50),
        delay_ms: int = Query(default=20, ge=0, le=1000),
        stream_id: str | None = Query(default=None),
    ) -> StreamingResponse:
        sid = stream_id or str(uuid.uuid4())
        active_streams[sid] = True
        words = prompt.split() or ["ready"]

        async def _events():
            try:
                progress_feed.publish("stream", sid, "started")
                for idx in range(chunks):
                    if not active_streams.get(sid, False) or await request.is_disconnected():
                        progress_feed.publish("stream", sid, "stopped", detail={"chunk": idx})
                        yield f"data: {json.dumps({'stream_id': sid, 'stopped': True, 'index': idx})}\n\n"
                        return
                    token = words[idx % len(words)]
                    payload = {"stream_id": sid, "index": idx, "token": token, "done": idx == chunks - 1}
                    yield f"data: {json.dumps(payload)}\n\n"
                    if delay_ms:
                        await asyncio.sleep(delay_ms / 1000.0)
                progress_feed.publish("stream", sid, "completed")
            finally:
                active_streams.pop(sid, None)

        return StreamingResponse(_events(), media_type="text/event-stream")

    @app.post("/api/v1/stream/{stream_id}/stop", tags=["7. M4 Streaming & Live Feed"], summary="Stop an active SSE stream mid-flight", dependencies=[Depends(_require_auth)])
    async def stop_stream(stream_id: str) -> dict[str, Any]:
        active_streams[stream_id] = False
        return {"stream_id": stream_id, "stopped": True}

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
                # Non-blocking check for client stop command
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

    @app.get("/api/v1/feed", tags=["7. M4 Streaming & Live Feed"], summary="Subscribe to unified live progress feed (SSE)", dependencies=[Depends(_require_auth)])
    async def live_feed_sse(request: Request, max_events: int = Query(default=10, ge=1, le=200)) -> StreamingResponse:
        async def _events():
            sent = 0
            async with progress_feed.subscribe() as queue:
                for past in progress_feed.recent(limit=5):
                    yield f"data: {json.dumps(past)}\n\n"
                    sent += 1
                    if sent >= max_events:
                        return
                while sent < max_events:
                    if await request.is_disconnected():
                        return
                    try:
                        ev = await asyncio.wait_for(queue.get(), timeout=1.0)
                        yield f"data: {json.dumps(ev)}\n\n"
                        sent += 1
                    except TimeoutError:
                        yield ": keep-alive\n\n"

        return StreamingResponse(_events(), media_type="text/event-stream")

    @app.get("/api/v1/feed/history", tags=["7. M4 Streaming & Live Feed"], summary="View recent unified progress feed events", dependencies=[Depends(_require_auth)])
    async def feed_history(limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
        return progress_feed.recent(limit=limit)

    # ------------------------------------------------------------------
    # 8. M4 Jobs & Schedules
    # ------------------------------------------------------------------
    @app.post("/api/v1/jobs", tags=["8. M4 Jobs & Schedules"], summary="Enqueue persistent priority background job", dependencies=[Depends(_require_auth)], status_code=status.HTTP_201_CREATED)
    async def enqueue_job(body: JobCreate) -> dict[str, Any]:
        return await jobs_svc.enqueue(
            body.job_type,
            body.payload,
            priority=body.priority,
            max_attempts=body.max_attempts,
            backoff_seconds=body.backoff_seconds,
        )

    @app.get("/api/v1/jobs", tags=["8. M4 Jobs & Schedules"], summary="List background jobs (optional status filter)", dependencies=[Depends(_require_auth)])
    async def list_jobs(status_filter: str | None = Query(default=None, alias="status")) -> list[dict[str, Any]]:
        return await jobs_svc.list_jobs(status=status_filter)

    @app.get("/api/v1/jobs/{job_id}", tags=["8. M4 Jobs & Schedules"], summary="Get background job status & result", dependencies=[Depends(_require_auth)])
    async def get_job(job_id: str) -> dict[str, Any]:
        return await jobs_svc.get_job(job_id)

    @app.post("/api/v1/jobs/{job_id}/cancel", tags=["8. M4 Jobs & Schedules"], summary="Cancel a pending or running job", dependencies=[Depends(_require_auth)])
    async def cancel_job(job_id: str) -> dict[str, Any]:
        return await jobs_svc.cancel_job(job_id)

    @app.post("/api/v1/jobs/run-next", tags=["8. M4 Jobs & Schedules"], summary="Run due pending jobs immediately", dependencies=[Depends(_require_auth)])
    async def run_pending_jobs(as_of: datetime | None = Query(default=None)) -> list[dict[str, Any]]:
        return await jobs_svc.run_pending_once(as_of=as_of)

    @app.post("/api/v1/schedules", tags=["8. M4 Jobs & Schedules"], summary="Create one-off or repeating timezone-aware schedule", dependencies=[Depends(_require_auth)], status_code=status.HTTP_201_CREATED)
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

    @app.get("/api/v1/schedules", tags=["8. M4 Jobs & Schedules"], summary="List scheduled jobs", dependencies=[Depends(_require_auth)])
    async def list_schedules() -> list[dict[str, Any]]:
        return await sched_svc.list_schedules()

    @app.post("/api/v1/schedules/tick", tags=["8. M4 Jobs & Schedules"], summary="Trigger missed/due schedules using missed_policy", dependencies=[Depends(_require_auth)])
    async def tick_schedules(body: ScheduleTickRequest | None = None) -> dict[str, Any]:
        return await sched_svc.tick(as_of=body.as_of if body else None)

    # ------------------------------------------------------------------
    # 9. M4 Resumable Uploads
    # ------------------------------------------------------------------
    @app.post("/api/v1/uploads/init", tags=["9. M4 Resumable Uploads"], summary="Start resumable upload session", dependencies=[Depends(_require_auth)], status_code=status.HTTP_201_CREATED)
    async def init_upload(body: UploadInitRequest) -> dict[str, Any]:
        return await upload_svc.init_upload(
            filename=body.filename,
            total_bytes=body.total_bytes,
            target_rel_path=body.target_rel_path,
            declared_content_type=body.declared_content_type,
        )

    @app.get("/api/v1/uploads/{upload_id}", tags=["9. M4 Resumable Uploads"], summary="Check upload progress & status", dependencies=[Depends(_require_auth)])
    async def get_upload(upload_id: str) -> dict[str, Any]:
        return await upload_svc.get_upload(upload_id)

    @app.put("/api/v1/uploads/{upload_id}/chunk", tags=["9. M4 Resumable Uploads"], summary="Append bytes or text chunk at offset (Swagger-friendly)", dependencies=[Depends(_require_auth)])
    async def upload_chunk(
        upload_id: str,
        request: Request,
        offset: int = Query(default=0, ge=0),
        text: str | None = Query(default=None, description="Optional UTF-8 chunk text for quick Swagger UI testing"),
    ) -> dict[str, Any]:
        raw = text.encode("utf-8") if text is not None else await request.body()
        return await upload_svc.append_chunk(upload_id, offset=offset, chunk=raw)

    @app.post("/api/v1/uploads/{upload_id}/finalize", tags=["9. M4 Resumable Uploads"], summary="Verify upload safety and save (optionally start import job)", dependencies=[Depends(_require_auth)])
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

    @app.post("/api/v1/uploads/{upload_id}/cancel", tags=["9. M4 Resumable Uploads"], summary="Cancel upload and discard temp chunks", dependencies=[Depends(_require_auth)])
    async def cancel_upload(upload_id: str) -> dict[str, Any]:
        return await upload_svc.cancel_upload(upload_id)

    # ------------------------------------------------------------------
    # Invalidation-Safe Cached Daily Briefing (under Section 6)
    # ------------------------------------------------------------------
    @app.get("/api/v1/briefing", tags=["6. Hooks & Briefing Cache"], summary="Get cached daily briefing (invalidates on data changes)", dependencies=[Depends(_require_auth)])
    async def daily_briefing() -> dict[str, Any]:
        cached = await cache_svc.get("daily_briefing")
        if cached is not None:
            return {**cached, "cached": True}

        notes = await note_svc.list()
        tasks = await task_svc.list()
        events = await cal_svc.list_occurrences()
        summary = {
            "open_tasks": sum(1 for t in tasks if t["status"] in {"open", "in_progress"}),
            "total_notes": len(notes),
            "upcoming_events": len(events),
            "top_task": tasks[0]["title"] if tasks else None,
        }
        await cache_svc.set("daily_briefing", summary, namespace="briefing", ttl_seconds=300)
        return {**summary, "cached": False}

    # ------------------------------------------------------------------
    # 10. M5 LLM Gateway & Usage
    # ------------------------------------------------------------------
    @app.get("/api/v1/llm/models", tags=["10. M5 LLM Gateway & Usage"], summary="List registered models, token prices & availability", dependencies=[Depends(_require_auth)])
    async def list_llm_models() -> list[dict[str, Any]]:
        return await registry_svc.list_models()

    @app.post("/api/v1/llm/models", tags=["10. M5 LLM Gateway & Usage"], summary="Add or update model & token pricing in registry", dependencies=[Depends(_require_auth)])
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

    @app.put("/api/v1/llm/default-model", tags=["10. M5 LLM Gateway & Usage"], summary="Validate availability and switch default model (with strength/cost warnings)", dependencies=[Depends(_require_auth)])
    async def set_default_llm_model(body: LLMDefaultModelRequest) -> dict[str, Any]:
        return await registry_svc.set_default_model(body.model_id)

    @app.patch("/api/v1/llm/settings", tags=["10. M5 LLM Gateway & Usage"], summary="Update runtime retry & fallback configuration", dependencies=[Depends(_require_auth)])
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

    @app.get("/api/v1/llm/usage", tags=["10. M5 LLM Gateway & Usage"], summary="List individual LLM requests & attempt records (including failures/fallbacks)", dependencies=[Depends(_require_auth)])
    async def list_llm_usage(limit: int = Query(default=50, ge=1, le=500)) -> list[dict[str, Any]]:
        return await gateway_svc.list_usage(limit=limit)

    @app.get("/api/v1/llm/usage/summary", tags=["10. M5 LLM Gateway & Usage"], summary="Get total LLM cost, token counts & breakdown by model/assistant", dependencies=[Depends(_require_auth)])
    async def llm_usage_summary() -> dict[str, Any]:
        return await gateway_svc.usage_summary()

    # ------------------------------------------------------------------
    # 11. M5 Assistants & Chats
    # ------------------------------------------------------------------
    @app.post("/api/v1/assistants/chat", tags=["11. M5 Assistants & Chats"], summary="Chat with general, personalised, calendar, or task LangGraph assistant", dependencies=[Depends(_require_auth)])
    async def chat_with_assistant(body: AssistantChatRequest) -> dict[str, Any]:
        return await assistant_svc.chat(
            assistant_name=body.assistant,
            message=body.message,
            conversation_id=body.conversation_id,
            model_id=body.model_id,
            run_id=_REQUEST_ID.get() or None,
        )

    @app.get("/api/v1/conversations", tags=["11. M5 Assistants & Chats"], summary="List saved M2 conversations", dependencies=[Depends(_require_auth)])
    async def list_conversations(limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
        return await repo.list_conversations(limit=limit)

    @app.get("/api/v1/conversations/{conversation_id}", tags=["11. M5 Assistants & Chats"], summary="Read a conversation with all persisted turns", dependencies=[Depends(_require_auth)])
    async def get_conversation(conversation_id: str) -> dict[str, Any]:
        return await repo.get_conversation(conversation_id)

    @app.get("/api/v1/memory-facts", tags=["11. M5 Assistants & Chats"], summary="List saved user preferences and memory rules", dependencies=[Depends(_require_auth)])
    async def list_memory_facts(subject: str | None = Query(default=None)) -> list[dict[str, Any]]:
        return await repo.list_memory_facts(subject=subject)

    return app
