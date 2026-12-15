"""Pydantic request schemas for the Local Desktop Assistant HTTP API (v1)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    description: str = ""
    status: str = Field(default="open", pattern="^(open|in_progress|completed|cancelled)$")
    priority: int = Field(default=3, ge=1, le=5)
    due_at: datetime | None = None


class TaskUpdate(BaseModel):
    expected_version: int = Field(ge=1)
    title: str | None = None
    description: str | None = None
    status: str | None = Field(default=None, pattern="^(open|in_progress|completed|cancelled)$")
    priority: int | None = Field(default=None, ge=1, le=5)
    due_at: datetime | None = None
    on_conflict: str = Field(default="auto_merge", pattern="^(auto_merge|raise)$")


class NoteCreate(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    content: str = ""
    tags: list[str] = Field(default_factory=list)
    rel_path: str | None = None


class NoteUpdate(BaseModel):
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
    title: str = Field(min_length=1, max_length=500)
    description: str = ""
    timezone: str = "UTC"
    start_at: datetime
    end_at: datetime
    recurrence: RecurrenceInput | None = None
    exdates: list[str] = Field(default_factory=list)
    overrides: dict[str, dict[str, Any]] = Field(default_factory=dict)


class EventUpdate(BaseModel):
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
    path: str = Field(min_length=1)
    content: str
