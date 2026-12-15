"""FastAPI local HTTP API (v1) wired to M1 observability, M2 async DB, and M3 services."""

from __future__ import annotations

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

from fastapi import Depends, FastAPI, Header, Query, Request, status
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from assistant.api.schemas import (
    EventCreate,
    EventUpdate,
    FileWrite,
    NoteCreate,
    NoteUpdate,
    TaskCreate,
    TaskUpdate,
)
from assistant.config import SettingsManager
from assistant.db.migrations import current_revision
from assistant.db.repositories import AssistantRepository
from assistant.db.seed import load_lumora_seed_data
from assistant.errors import AccessDeniedError, AssistantError, ConflictError, RateLimitError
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


def create_app(
    settings_manager: SettingsManager,
    repo: AssistantRepository,
    *,
    db_path: Path | str | None = None,
    hooks: EventHookBus | None = None,
    tracker: RunTracker | None = None,
    lifespan: Any = None,
) -> FastAPI:
    """Create the FastAPI application with auth, limits, idempotency, and /api/v1 routes."""
    app = FastAPI(
        title="Local Desktop Assistant API",
        version="v1",
        description=(
            "Local-first API for calendar, tasks, notes, and workspace-confined files. "
            "Future breaking versions will serve deprecated routes with Deprecation and Sunset headers."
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
    # Health & Evaluator Info
    # ------------------------------------------------------------------
    @app.get("/api/v1/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "api_version": "v1"}

    @app.get("/api/v1/system/info", dependencies=[Depends(_require_auth)])
    async def system_info() -> dict[str, Any]:
        return {
            "app_name": settings_manager.current.app_name,
            "api_version": "v1",
            "alembic_revision": current_revision(db_path) if db_path else None,
            "data_dir": str(settings_manager.current.data_dir),
            "allowed_workspaces": [str(p) for p in boundary.allowed_roots],
            "recent_runs": run_tracker.list_runs(limit=10),
        }

    @app.post("/api/v1/seed", dependencies=[Depends(_require_auth)])
    async def seed_data() -> dict[str, int]:
        return await load_lumora_seed_data(repo)

    # ------------------------------------------------------------------
    # Tasks
    # ------------------------------------------------------------------
    @app.post("/api/v1/tasks", dependencies=[Depends(_require_auth)])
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

    @app.get("/api/v1/tasks", dependencies=[Depends(_require_auth)])
    async def list_tasks(status_filter: str | None = Query(default=None, alias="status")) -> list[dict[str, Any]]:
        return await task_svc.list(status=status_filter)

    @app.get("/api/v1/tasks/{task_id}", dependencies=[Depends(_require_auth)])
    async def get_task(task_id: str) -> dict[str, Any]:
        return await task_svc.get(task_id)

    @app.patch("/api/v1/tasks/{task_id}", dependencies=[Depends(_require_auth)])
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

    @app.delete("/api/v1/tasks/{task_id}", dependencies=[Depends(_require_auth)])
    async def delete_task(task_id: str) -> dict[str, Any]:
        return await task_svc.delete(task_id, changed_by="api")

    # ------------------------------------------------------------------
    # Notes, History, Restore & Unified Search
    # ------------------------------------------------------------------
    @app.post("/api/v1/notes", dependencies=[Depends(_require_auth)])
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

    @app.get("/api/v1/notes", dependencies=[Depends(_require_auth)])
    async def list_notes() -> list[dict[str, Any]]:
        return await note_svc.list()

    @app.get("/api/v1/notes/{note_id}", dependencies=[Depends(_require_auth)])
    async def get_note(note_id: str) -> dict[str, Any]:
        return await note_svc.get(note_id)

    @app.patch("/api/v1/notes/{note_id}", dependencies=[Depends(_require_auth)])
    async def update_note(note_id: str, body: NoteUpdate) -> dict[str, Any]:
        res = await note_svc.update(note_id, **body.model_dump(), changed_by="api")
        return {
            "record": res.record,
            "had_conflict": res.had_conflict,
            "conflicted_fields": res.conflicted_fields,
        }

    @app.delete("/api/v1/notes/{note_id}", dependencies=[Depends(_require_auth)])
    async def delete_note(note_id: str) -> dict[str, Any]:
        return await note_svc.delete(note_id, changed_by="api")

    @app.post("/api/v1/notes/{note_id}/restore", dependencies=[Depends(_require_auth)])
    async def restore_deleted_note(note_id: str) -> dict[str, Any]:
        return await note_svc.restore(note_id, changed_by="api")

    @app.get("/api/v1/notes/{note_id}/history", dependencies=[Depends(_require_auth)])
    async def note_history(note_id: str) -> list[dict[str, Any]]:
        return await note_svc.history(note_id)

    @app.post("/api/v1/notes/{note_id}/restore/{target_version}", dependencies=[Depends(_require_auth)])
    async def restore_note_version(note_id: str, target_version: int) -> dict[str, Any]:
        return await note_svc.restore_version(note_id, target_version, changed_by="api")

    @app.get("/api/v1/search", dependencies=[Depends(_require_auth)])
    async def search(
        q: str = Query(min_length=1), limit: int = Query(default=20, ge=1, le=100)
    ) -> list[dict[str, Any]]:
        return await note_svc.search(q, limit=limit)

    # ------------------------------------------------------------------
    # Calendar Events
    # ------------------------------------------------------------------
    @app.post("/api/v1/events", dependencies=[Depends(_require_auth)])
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

    @app.get("/api/v1/events", dependencies=[Depends(_require_auth)])
    async def list_events(
        start: datetime | None = Query(default=None),
        end: datetime | None = Query(default=None),
    ) -> list[dict[str, Any]]:
        return await cal_svc.list_occurrences(range_start=start, range_end=end)

    @app.patch("/api/v1/events/{event_id}", dependencies=[Depends(_require_auth)])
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
    # Workspace Files, Hooks & Retention Preview/Purge
    # ------------------------------------------------------------------
    @app.get("/api/v1/files", dependencies=[Depends(_require_auth)])
    async def list_files(path: str = Query(default=".")) -> list[dict[str, object]]:
        return file_svc.list_files(path)

    @app.get("/api/v1/files/content", dependencies=[Depends(_require_auth)])
    async def read_file(path: str = Query(min_length=1)) -> dict[str, str]:
        return file_svc.read_text(path)

    @app.post("/api/v1/files", dependencies=[Depends(_require_auth)])
    async def write_file(body: FileWrite) -> dict[str, object]:
        return file_svc.write_text(body.path, body.content)

    @app.delete("/api/v1/files", dependencies=[Depends(_require_auth)])
    async def delete_file(path: str = Query(min_length=1)) -> dict[str, str]:
        return file_svc.delete_file(path)

    @app.get("/api/v1/hooks", dependencies=[Depends(_require_auth)])
    async def list_hooks(limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
        return await hook_bus.list_deliveries(limit=limit)

    @app.get("/api/v1/retention/preview", dependencies=[Depends(_require_auth)])
    async def retention_preview(within_days: int = Query(default=30, ge=1, le=3650)) -> dict[str, Any]:
        return {
            "rules": repo.retention.describe(),
            "expiring": await repo.preview_expiring(within_days=within_days),
        }

    @app.post("/api/v1/retention/purge", dependencies=[Depends(_require_auth)])
    async def retention_purge() -> dict[str, int]:
        return await repo.purge_expired()

    return app
