"""Pydantic request schemas with realistic Swagger UI examples."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class TaskCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "title": "Approve Helio Foods forecast",
                "description": "Verify March 2026 Beacon pilot demand numbers",
                "status": "open",
                "priority": 1,
            }
        }
    )

    title: str = Field(min_length=1, max_length=500)
    description: str = ""
    status: str = Field(default="open", pattern="^(open|in_progress|completed|cancelled)$")
    priority: int = Field(default=3, ge=1, le=5)
    due_at: datetime | None = None


class TaskUpdate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"example": {"expected_version": 1, "status": "completed"}}
    )

    expected_version: int = Field(ge=1)
    title: str | None = None
    description: str | None = None
    status: str | None = Field(default=None, pattern="^(open|in_progress|completed|cancelled)$")
    priority: int | None = Field(default=None, ge=1, le=5)
    due_at: datetime | None = None
    on_conflict: str = Field(default="auto_merge", pattern="^(auto_merge|raise)$")


class NoteCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "title": "Alpha Cutover Review",
                "content": "Orion warehouse cutover checklist confirmed at 09:30 IST.",
                "tags": ["alpha", "orion"],
            }
        }
    )

    title: str = Field(min_length=1, max_length=500)
    content: str = ""
    tags: list[str] = Field(default_factory=list)
    rel_path: str | None = None


class NoteUpdate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "expected_version": 1,
                "content": "Updated note content",
                "tags": ["reviewed"],
                "on_conflict": "auto_merge",
            }
        }
    )

    expected_version: int = Field(ge=1)
    title: str | None = None
    content: str | None = None
    tags: list[str] | None = None
    on_conflict: str = Field(default="auto_merge", pattern="^(auto_merge|raise)$")


class RecurrenceInput(BaseModel):
    freq: str = Field(pattern="^(daily|weekly|monthly)$")
    interval: int = Field(default=1, ge=1, le=365)
    count: int | None = Field(default=None, ge=1, le=1000)
    until: datetime | None = None


class EventCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "title": "Beacon Weekly Sync",
                "description": "Cross-timezone review",
                "timezone": "Asia/Kolkata",
                "start_at": "2026-03-04T23:00:00+05:30",
                "end_at": "2026-03-05T00:00:00+05:30",
                "recurrence": {"freq": "weekly", "interval": 1, "count": 3},
                "exdates": ["2026-03-11"],
            }
        }
    )

    title: str = Field(min_length=1, max_length=500)
    description: str = ""
    timezone: str = "UTC"
    start_at: datetime
    end_at: datetime
    recurrence: RecurrenceInput | None = None
    exdates: list[str] = Field(default_factory=list)
    overrides: dict[str, dict[str, Any]] = Field(default_factory=dict)


class EventUpdate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "expected_version": 1,
                "title": "Beacon Sync (Rescheduled)",
                "on_conflict": "auto_merge",
            }
        }
    )

    expected_version: int = Field(ge=1)
    title: str | None = None
    description: str | None = None
    timezone: str | None = None
    start_at: datetime | None = None
    end_at: datetime | None = None
    exdates: list[str] | None = None
    overrides: dict[str, dict[str, Any]] | None = None
    on_conflict: str = Field(default="auto_merge", pattern="^(auto_merge|raise)$")


class FileWrite(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "path": "notes/evaluator-check.txt",
                "content": "Safe workspace file write",
            }
        }
    )

    path: str = Field(min_length=1)
    content: str


class JobCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "job_type": "import_document",
                "payload": {"path": "notes/demo.txt", "steps": 6, "step_delay": 0.3},
                "priority": 1,
                "max_attempts": 3,
                "backoff_seconds": 1.0,
            }
        }
    )

    job_type: str = Field(min_length=1, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)
    priority: int = Field(default=5, ge=1, le=10)
    max_attempts: int = Field(default=3, ge=1, le=20)
    backoff_seconds: float = Field(default=1.0, ge=0.0, le=3600.0)


class ScheduleCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Weekend Briefing Catch-up",
                "job_type": "daily_briefing",
                "payload": {},
                "timezone": "Asia/Kolkata",
                "freq": "daily",
                "interval": 1,
                "missed_policy": "merge",
                "next_run_at": "2026-12-14T08:00:00+05:30",
            }
        }
    )

    name: str = Field(min_length=1, max_length=250)
    job_type: str = Field(min_length=1, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)
    timezone: str = "UTC"
    freq: str = Field(default="once", pattern="^(once|daily|weekly|monthly)$")
    interval: int = Field(default=1, ge=1, le=365)
    missed_policy: str = Field(default="run_late", pattern="^(run_late|drop|merge)$")
    next_run_at: datetime


class ScheduleTickRequest(BaseModel):
    as_of: datetime | None = None


class UploadInitRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "filename": "hello.txt",
                "total_bytes": 12,
                "target_rel_path": "uploads/hello.txt",
                "declared_content_type": "text/plain",
            }
        }
    )

    filename: str = Field(min_length=1, max_length=255)
    total_bytes: int = Field(ge=1)
    target_rel_path: str = Field(min_length=1, max_length=500)
    declared_content_type: str = "text/plain"
