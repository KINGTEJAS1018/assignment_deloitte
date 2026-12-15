"""FastAPI application factory, middleware, auth, and /api/v1 routes (Milestone 3)."""

from __future__ import annotations

import hashlib
import json
import secrets
import time
import uuid
from collections import deque
from contextvars import ContextVar
from datetime import datetime
from typing import Any

from fastapi import Depends, FastAPI, Header, Query, Request, status
from fastapi.responses import JSONResponse

from assistant.api.schemas import (
    EventCreateRequest,
    EventUpdateRequest,
    FileWriteRequest,
    NoteCreateRequest,
    NoteUpdateRequest,
    TaskCreateRequest,
    TaskUpdateRequest,
)
from assistant.core.config import SettingsManager
from assistant.core.errors import (
    AccessDeniedError,
    AssistantError,
    IdempotencyConflictError,
    MergeConflictError,
    PayloadTooLargeError,
    RateLimitError,
    RecordNotFoundError,
)
from assistant.core.logging import SecretScrubber
from assistant.core.models import CalendarEvent, Note, Task, TaskStatus
from assistant.core.observability import ObservabilitySystem
from assistant.data.repositories import AssistantStore
from assistant.services import (
    CalendarService,
    EventHookBus,
    FileService,
    NoteService,
    TaskService,
    WorkspaceBoundary,
)

_REQUEST_ID_CTX: ContextVar[str] = ContextVar("assistant_request_id", default="")


class _SlidingWindowRateLimiter:
    def __init__(self) -> None:
        self._timestamps: deque[float] = deque()

    def check(self, limit_per_minute: int) -> None:
        now = time.monotonic()
        cutoff = now - 60.0
        while self._timestamps and self._timestamps[0] < cutoff:
            self._timestamps.popleft()
        if len(self._timestamps) >= limit_per_minute:
            raise RateLimitError(limit_per_minute)
        self._timestamps.append(now)


def _hash_payload(method: str, path: str, body: dict[str, Any]) -> str:
    canonical = json.dumps({"m": method, "p": path, "b": body}, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def create_app(
    settings_manager: SettingsManager,
    store: AssistantStore,
    *,
    hooks: EventHookBus | None = None,
    observability: ObservabilitySystem | None = None,
    scrubber: SecretScrubber | None = None,
) -> FastAPI:
    """Build the FastAPI local API wired to isolated services and M1 observability."""
    app = FastAPI(
        title="Local Desktop Assistant API",
        version=settings_manager.current.api_version,
        description=(
            "Local-first API for calendar, tasks, notes, and workspace-confined files. "
            "Older API versions emit Deprecation and Sunset headers before removal."
        ),
    )

    hook_bus = hooks or EventHookBus(store)
    task_svc = TaskService(store, hook_bus)
    note_svc = NoteService(store)
    cal_svc = CalendarService(store, hook_bus)
    boundary = WorkspaceBoundary(settings_manager.current.allowed_workspaces)
    file_svc = FileService(boundary)
    rate_limiter = _SlidingWindowRateLimiter()
    safe_scrubber = scrubber or SecretScrubber(
        [settings_manager.current.api_token.get_secret_value()]
    )

    def _error_response(http_status: int, code: str, message: str, details: dict[str, Any] | None = None) -> JSONResponse:
        rid = _REQUEST_ID_CTX.get("") or None
        return JSONResponse(
            status_code=http_status,
            content={
                "code": code,
                "message": safe_scrubber.scrub_text(message),
                "details": safe_scrubber.scrub_value(details or {}),
                "run_id": rid,
            },
        )

    @app.exception_handler(AssistantError)
    async def _assistant_error_handler(_req: Request, exc: AssistantError) -> JSONResponse:
        status_map = {
            RecordNotFoundError: status.HTTP_404_NOT_FOUND,
            MergeConflictError: status.HTTP_409_CONFLICT,
            IdempotencyConflictError: status.HTTP_409_CONFLICT,
            AccessDeniedError: status.HTTP_403_FORBIDDEN,
            RateLimitError: status.HTTP_429_TOO_MANY_REQUESTS,
            PayloadTooLargeError: status.HTTP_413_CONTENT_TOO_LARGE,
        }
        code_status = status_map.get(type(exc), status.HTTP_400_BAD_REQUEST)
        return _error_response(code_status, exc.code, exc.message, exc.details)

    @app.exception_handler(ValueError)
    async def _value_error_handler(_req: Request, exc: ValueError) -> JSONResponse:
        return _error_response(status.HTTP_422_UNPROCESSABLE_CONTENT, "validation_error", str(exc))

    @app.middleware("http")
    async def _request_guard_and_observability(request: Request, call_next: Any) -> Any:
        corr_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        token = _REQUEST_ID_CTX.set(corr_id)
        settings = settings_manager.current

        try:
            # 1. Request size check
            content_len = request.headers.get("content-length")
            if content_len and int(content_len) > settings.max_request_bytes:
                return _error_response(
                    status.HTTP_413_CONTENT_TOO_LARGE,
                    "payload_too_large",
                    f"Request exceeds max_request_bytes ({settings.max_request_bytes}).",
                )
            raw_body = await request.body()
            if len(raw_body) > settings.max_request_bytes:
                return _error_response(
                    status.HTTP_413_CONTENT_TOO_LARGE,
                    "payload_too_large",
                    f"Request exceeds max_request_bytes ({settings.max_request_bytes}).",
                )

            # 2. Sliding-window rate limit (skip /health)
            if request.url.path != "/api/v1/health":
                try:
                    rate_limiter.check(settings.rate_limit_per_minute)
                except RateLimitError as exc:
                    return _error_response(
                        status.HTTP_429_TOO_MANY_REQUESTS, exc.code, exc.message, exc.details
                    )

            # 3. M1 Observability correlation
            if observability is not None:
                with observability.start_run(
                    "api", f"{request.method} {request.url.path}", run_id=corr_id
                ) as scope:
                    response = await call_next(request)
                    scope.record(
                        "http.response",
                        metadata={"status_code": response.status_code, "path": request.url.path},
                    )
            else:
                response = await call_next(request)

            response.headers["X-Request-ID"] = corr_id
            response.headers["X-API-Version"] = settings.api_version
            return response
        finally:
            _REQUEST_ID_CTX.reset(token)

    def _require_auth(authorization: str | None = Header(default=None)) -> None:
        expected = settings_manager.current.api_token.get_secret_value()
        if not authorization or not authorization.startswith("Bearer "):
            raise AccessDeniedError("Missing or malformed Bearer token.")
        provided = authorization.removeprefix("Bearer ").strip()
        if not secrets.compare_digest(provided, expected):
            raise AccessDeniedError("Invalid API token.")

    def _run_idempotent(
        request: Request,
        idem_key: str | None,
        payload: dict[str, Any],
        handler: Any,
        *,
        status_code: int = status.HTTP_200_OK,
    ) -> JSONResponse:
        if idem_key:
            req_hash = _hash_payload(request.method, request.url.path, payload)
            cached = store.get_idempotency_record(idem_key)
            if cached is not None:
                if cached["request_hash"] != req_hash:
                    raise IdempotencyConflictError(idem_key)
                return JSONResponse(status_code=cached["status_code"], content=cached["response"])

            result = handler()
            store.save_idempotency_record(
                key=idem_key,
                method=request.method,
                path=request.url.path,
                request_hash=req_hash,
                status_code=status_code,
                response=result,
            )
            return JSONResponse(status_code=status_code, content=result)

        return JSONResponse(status_code=status_code, content=handler())

    # ------------------------------------------------------------------
    # Health (Unauthenticated)
    # ------------------------------------------------------------------
    @app.get("/api/v1/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "api_version": settings_manager.current.api_version}

    # ------------------------------------------------------------------
    # Tasks
    # ------------------------------------------------------------------
    @app.post("/api/v1/tasks", dependencies=[Depends(_require_auth)])
    def create_task(
        body: TaskCreateRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        def _do() -> dict[str, Any]:
            t = task_svc.create(Task(**body.model_dump()))
            return t.model_dump(mode="json")

        return _run_idempotent(
            request,
            idempotency_key,
            body.model_dump(mode="json"),
            _do,
            status_code=status.HTTP_201_CREATED,
        )

    @app.get("/api/v1/tasks", dependencies=[Depends(_require_auth)])
    def list_tasks(status_filter: TaskStatus | None = Query(default=None, alias="status")) -> list[dict[str, Any]]:
        return [t.model_dump(mode="json") for t in task_svc.list(status=status_filter)]

    @app.get("/api/v1/tasks/{task_id}", dependencies=[Depends(_require_auth)])
    def get_task(task_id: str) -> dict[str, Any]:
        return task_svc.get(task_id).model_dump(mode="json")

    @app.patch("/api/v1/tasks/{task_id}", dependencies=[Depends(_require_auth)])
    def update_task(
        task_id: str,
        body: TaskUpdateRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        def _do() -> dict[str, Any]:
            res = task_svc.update(task_id, **body.model_dump())
            return {
                "record": res.record.model_dump(mode="json"),
                "had_conflict": res.had_conflict,
                "conflicted_fields": res.conflicted_fields,
            }

        return _run_idempotent(request, idempotency_key, body.model_dump(mode="json"), _do)

    @app.delete("/api/v1/tasks/{task_id}", dependencies=[Depends(_require_auth)])
    def delete_task(task_id: str) -> dict[str, Any]:
        return task_svc.delete(task_id).model_dump(mode="json")

    # ------------------------------------------------------------------
    # Notes & Unified Search
    # ------------------------------------------------------------------
    @app.post("/api/v1/notes", dependencies=[Depends(_require_auth)])
    def create_note(
        body: NoteCreateRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        def _do() -> dict[str, Any]:
            return note_svc.create(Note(**body.model_dump())).model_dump(mode="json")

        return _run_idempotent(
            request,
            idempotency_key,
            body.model_dump(mode="json"),
            _do,
            status_code=status.HTTP_201_CREATED,
        )

    @app.get("/api/v1/notes", dependencies=[Depends(_require_auth)])
    def list_notes() -> list[dict[str, Any]]:
        return [n.model_dump(mode="json") for n in note_svc.list()]

    @app.patch("/api/v1/notes/{note_id}", dependencies=[Depends(_require_auth)])
    def update_note(note_id: str, body: NoteUpdateRequest) -> dict[str, Any]:
        res = note_svc.update(note_id, **body.model_dump())
        return {
            "record": res.record.model_dump(mode="json"),
            "had_conflict": res.had_conflict,
            "conflicted_fields": res.conflicted_fields,
        }

    @app.get("/api/v1/search", dependencies=[Depends(_require_auth)])
    def search(q: str = Query(min_length=1), limit: int = Query(default=20, ge=1, le=100)) -> list[dict[str, Any]]:
        return [
            {
                "entity_type": h.entity_type,
                "entity_id": h.entity_id,
                "title": h.title,
                "snippet": h.snippet,
                "rank": h.rank,
            }
            for h in note_svc.search(q, limit=limit)
        ]

    # ------------------------------------------------------------------
    # Calendar Events & Recurrence Expansion
    # ------------------------------------------------------------------
    @app.post("/api/v1/events", dependencies=[Depends(_require_auth)])
    def create_event(
        body: EventCreateRequest,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        def _do() -> dict[str, Any]:
            created, clashes = cal_svc.create(CalendarEvent(**body.model_dump()))
            return {"event": created.model_dump(mode="json"), "clash_hints": clashes}

        return _run_idempotent(
            request,
            idempotency_key,
            body.model_dump(mode="json"),
            _do,
            status_code=status.HTTP_201_CREATED,
        )

    @app.get("/api/v1/events", dependencies=[Depends(_require_auth)])
    def list_events(
        start: datetime | None = Query(default=None),
        end: datetime | None = Query(default=None),
    ) -> list[dict[str, Any]]:
        occs = cal_svc.list_occurrences(range_start=start, range_end=end)
        return [
            {
                "event_id": o.event_id,
                "occurrence_key": o.occurrence_key,
                "title": o.title,
                "description": o.description,
                "timezone": o.timezone,
                "start_at": o.start_at.isoformat(),
                "end_at": o.end_at.isoformat(),
                "is_recurring": o.is_recurring,
                "is_override": o.is_override,
            }
            for o in occs
        ]

    @app.patch("/api/v1/events/{event_id}", dependencies=[Depends(_require_auth)])
    def update_event(event_id: str, body: EventUpdateRequest) -> dict[str, Any]:
        res, clashes = cal_svc.update(event_id, **body.model_dump())
        return {
            "record": res.record.model_dump(mode="json"),
            "had_conflict": res.had_conflict,
            "conflicted_fields": res.conflicted_fields,
            "clash_hints": clashes,
        }

    # ------------------------------------------------------------------
    # Workspace-Confined Files & Hook Delivery Log
    # ------------------------------------------------------------------
    @app.get("/api/v1/files", dependencies=[Depends(_require_auth)])
    def list_files(path: str = Query(default=".")) -> list[dict[str, Any]]:
        return file_svc.list_files(path)

    @app.get("/api/v1/files/content", dependencies=[Depends(_require_auth)])
    def read_file_content(path: str = Query(min_length=1)) -> dict[str, str]:
        return file_svc.read_text(path)

    @app.post("/api/v1/files", dependencies=[Depends(_require_auth)])
    def write_file_content(body: FileWriteRequest) -> dict[str, Any]:
        return file_svc.write_text(body.path, body.content)

    @app.delete("/api/v1/files", dependencies=[Depends(_require_auth)])
    def delete_workspace_file(path: str = Query(min_length=1)) -> dict[str, str]:
        return file_svc.delete_file(path)

    @app.get("/api/v1/hooks", dependencies=[Depends(_require_auth)])
    def list_hook_deliveries(limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
        return hook_bus.list_deliveries(limit=limit)

    return app
