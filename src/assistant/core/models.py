"""Shared project terms and forward-compatible domain models."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, ClassVar, TypeVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TModel = TypeVar("TModel", bound="DomainModel")

# Registry mapping (model_name, from_version) -> upcaster(dict) -> dict
_UPCASTERS: dict[tuple[str, int], Callable[[dict[str, Any]], dict[str, Any]]] = {}


def utc_now() -> datetime:
    """Return current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def new_id() -> str:
    """Generate a unique string identifier."""
    return str(uuid.uuid4())


def ensure_tz_aware(value: datetime, tz_name: str = "UTC") -> datetime:
    """Attach the specified IANA timezone if a datetime is naive."""
    if value.tzinfo is not None:
        return value
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown timezone: '{tz_name}'") from exc
    return value.replace(tzinfo=tz)


def register_upcaster(
    model_name: str, from_version: int
) -> Callable[[Callable[[dict[str, Any]], dict[str, Any]]], Callable[[dict[str, Any]], dict[str, Any]]]:
    """Register a schema migration hook from `from_version` to `from_version + 1`."""

    def decorator(
        fn: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> Callable[[dict[str, Any]], dict[str, Any]]:
        _UPCASTERS[(model_name, from_version)] = fn
        return fn

    return decorator


def load_versioned_model(model_cls: type[TModel], raw_data: dict[str, Any]) -> TModel:
    """Deserialize a persisted payload, upcasting older schema versions sequentially."""
    data = dict(raw_data)
    target_version = model_cls.CURRENT_SCHEMA_VERSION
    version = int(data.get("schema_version", 1))
    model_name = model_cls.__name__

    while version < target_version:
        upcaster = _UPCASTERS.get((model_name, version))
        if upcaster is None:
            # Default forward-compatible step: bump version and rely on field defaults.
            version += 1
            data["schema_version"] = version
            continue
        data = upcaster(data)
        version = int(data.get("schema_version", version + 1))

    return model_cls.model_validate(data)


class TaskStatus(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class RunStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class DomainModel(BaseModel):
    """Base model carrying schema versioning and timezone-aware audit timestamps."""

    CURRENT_SCHEMA_VERSION: ClassVar[int] = 1

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    schema_version: int = Field(default=1, ge=1)
    version: int = Field(default=1, ge=1)
    id: str = Field(default_factory=new_id)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    deleted_at: datetime | None = None
    expires_at: datetime | None = None

    @field_validator("created_at", "updated_at", "deleted_at", "expires_at", mode="before")
    @classmethod
    def _coerce_tz(cls, value: Any) -> Any:
        if isinstance(value, datetime):
            return ensure_tz_aware(value, "UTC")
        return value


class Note(DomainModel):
    """A user note. File references are always relative to data_dir or a workspace."""

    title: str = Field(min_length=1, max_length=500)
    content: str = ""
    tags: list[str] = Field(default_factory=list)
    rel_path: str | None = None


class Task(DomainModel):
    """An actionable task managed by the user or assistants."""

    title: str = Field(min_length=1, max_length=500)
    description: str = ""
    status: TaskStatus = TaskStatus.OPEN
    due_at: datetime | None = None
    priority: int = Field(default=3, ge=1, le=5)

    @field_validator("due_at", mode="before")
    @classmethod
    def _coerce_due_tz(cls, value: Any) -> Any:
        if isinstance(value, datetime):
            return ensure_tz_aware(value, "UTC")
        return value


class RecurrenceRule(BaseModel):
    """Simple recurring schedule rule expanded in the event's IANA timezone."""

    freq: str = Field(pattern="^(daily|weekly|monthly)$")
    interval: int = Field(default=1, ge=1, le=365)
    count: int | None = Field(default=None, ge=1, le=1000)
    until: datetime | None = None


class CalendarEvent(DomainModel):
    """Timezone-aware calendar event supporting midnight-crossing spans and recurrence."""

    title: str = Field(min_length=1, max_length=500)
    description: str = ""
    timezone: str = "UTC"
    start_at: datetime
    end_at: datetime
    recurrence: RecurrenceRule | None = None
    exdates: list[str] = Field(default_factory=list)
    overrides: dict[str, dict[str, Any]] = Field(default_factory=dict)

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unknown IANA timezone: '{value}'") from exc
        return value

    @model_validator(mode="after")
    def _validate_times(self) -> CalendarEvent:
        self.start_at = ensure_tz_aware(self.start_at, self.timezone)
        self.end_at = ensure_tz_aware(self.end_at, self.timezone)
        if self.end_at < self.start_at:
            raise ValueError(
                f"Event end_at ({self.end_at.isoformat()}) must not precede "
                f"start_at ({self.start_at.isoformat()})."
            )
        return self

    @property
    def duration(self) -> timedelta:
        return self.end_at - self.start_at

    @property
    def crosses_midnight(self) -> bool:
        tz = ZoneInfo(self.timezone)
        return self.start_at.astimezone(tz).date() != self.end_at.astimezone(tz).date()


class Message(DomainModel):
    """Single message inside a conversation (UTF-8 safe)."""

    conversation_id: str
    role: str = Field(pattern="^(user|assistant|system|tool)$")
    content: str


class Conversation(DomainModel):
    """A conversation thread stored locally."""

    title: str = "Untitled Conversation"
    messages: list[Message] = Field(default_factory=list)


class WorkflowDefinition(DomainModel):
    """A reusable multi-step assistant workflow stored locally."""

    name: str = Field(min_length=1, max_length=250)
    description: str = ""
    definition: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True


class MemoryFact(DomainModel):
    """A long-term user memory fact with provenance and confidence."""

    subject: str = Field(min_length=1, max_length=250)
    fact_text: str = Field(min_length=1)
    source: str = "manual"
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
