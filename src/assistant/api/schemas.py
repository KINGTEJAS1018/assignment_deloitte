"""HTTP request and response schemas for the Milestone 3 Local API (v1)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from assistant.core.models import RecurrenceRule, TaskStatus


class TaskCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    description: str = ""
    status: TaskStatus = TaskStatus.OPEN
    priority: int = Field(default=3, ge=1, le=5)
    due_at: datetime | None = None


class TaskUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    title: str | None = None
    description: str | None = None
    status: TaskStatus | None = None
    priority: int | None = Field(default=None, ge=1, le=5)
    due_at: datetime | None = None
    on_conflict: str = Field(default="auto_merge", pattern="^(auto_merge|raise)$")


class NoteCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    content: str = ""
    tags: list[str] = Field(default_factory=list)
    rel_path: str | None = None


class NoteUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    title: str | None = None
    content: str | None = None
    tags: list[str] | None = None
    on_conflict: str = Field(default="auto_merge", pattern="^(auto_merge|raise)$")


class EventCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    description: str = ""
    timezone: str = "UTC"
    start_at: datetime
    end_at: datetime
    recurrence: RecurrenceRule | None = None
    exdates: list[str] = Field(default_factory=list)
    overrides: dict[str, dict[str, Any]] = Field(default_factory=dict)


class EventUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    title: str | None = None
    description: str | None = None
    timezone: str | None = None
    start_at: datetime | None = None
    end_at: datetime | None = None
    exdates: list[str] | None = None
    overrides: dict[str, dict[str, Any]] | None = None
    on_conflict: str = Field(default="auto_merge", pattern="^(auto_merge|raise)$")


class FileWriteRequest(BaseModel):
    path: str = Field(min_length=1)
    content: str
