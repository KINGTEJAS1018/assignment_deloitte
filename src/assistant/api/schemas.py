"""Pydantic request schemas with realistic Swagger UI examples."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SystemSettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    rate_limit_per_minute: int | None = Field(default=None, ge=1, le=100_000)
    max_request_bytes: int | None = Field(default=None, ge=512, le=50_000_000)
    max_concurrent_jobs: int | None = Field(default=None, ge=1, le=64)
    max_upload_bytes: int | None = Field(default=None, ge=1024, le=500_000_000)


class RecordListQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: str | None = Field(default=None, max_length=500)
    sort_by: str = Field(default="updated_at", pattern="^(updated_at|created_at|title|priority|due_at)$")
    descending: bool = True
    offset: int = Field(default=0, ge=0, le=1_000_000)
    limit: int = Field(default=50, ge=1, le=200)
    include_deleted: bool = False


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
    edit_scope: str = Field(default="series", pattern="^(occurrence|following|series)$")
    occurrence_key: str | None = Field(default=None, pattern="^\\d{4}-\\d{2}-\\d{2}$")
    recurrence: RecurrenceInput | None = None
    title: str | None = None
    description: str | None = None
    timezone: str | None = None
    start_at: datetime | None = None
    end_at: datetime | None = None
    exdates: list[str] | None = None
    overrides: dict[str, dict[str, Any]] | None = None
    on_conflict: str = Field(default="auto_merge", pattern="^(auto_merge|raise)$")

    @model_validator(mode="after")
    def validate_edit_scope(self) -> "EventUpdate":
        if self.edit_scope != "series" and not self.occurrence_key:
            raise ValueError("occurrence_key is required for occurrence and following edits")
        if self.edit_scope == "occurrence" and self.recurrence is not None:
            raise ValueError("recurrence changes apply to a whole series or its future occurrences")
        return self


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


class PolicyRuleRequest(BaseModel):
    actor: str = Field(min_length=1, max_length=128)
    action: str = Field(min_length=1, max_length=128)
    effect: str = Field(pattern="^(allow|ask|deny)$")
    scope: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(default="", max_length=500)


class PolicyDecisionRequest(BaseModel):
    actor: str = Field(min_length=1, max_length=128)
    action: str = Field(min_length=1, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)
    dry_run: bool = False


class ApprovalDecisionRequest(BaseModel):
    approved: bool
    reason: str = Field(default="", max_length=500)


class SafetyModeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dry_run: bool


class DataScopeRequest(BaseModel):
    scope: list[str] = Field(min_length=1, max_length=3)
    confirmation_token: str | None = None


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


class ScheduleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=250)
    payload: dict[str, Any] | None = None
    timezone: str | None = None
    freq: str | None = Field(default=None, pattern="^(once|daily|weekly|monthly)$")
    interval: int | None = Field(default=None, ge=1, le=365)
    missed_policy: str | None = Field(default=None, pattern="^(run_late|drop|merge)$")
    next_run_at: datetime | None = None
    is_active: bool | None = None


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


class LLMModelUpsert(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "anthropic/claude-haiku-5-5",
                "provider": "aicp",
                "model_name": "anthropic/claude-haiku-5-5",
                "tier": 1,
                "input_cost_per_1k": 0.0008,
                "output_cost_per_1k": 0.004,
                "api_key_env_var": "AICP_API_KEY",
                "is_enabled": True,
            }
        }
    )

    id: str = Field(min_length=1, max_length=128)
    provider: str = Field(min_length=1, max_length=64)
    model_name: str = Field(min_length=1, max_length=128)
    tier: int = Field(default=1, ge=1, le=5)
    input_cost_per_1k: float = Field(default=0.0, ge=0.0)
    output_cost_per_1k: float = Field(default=0.0, ge=0.0)
    api_key_env_var: str = Field(default="AICP_API_KEY", max_length=128)
    is_enabled: bool = True


class LLMModelUpdate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "input_cost_per_1k": 0.0008,
                "output_cost_per_1k": 0.004,
                "is_enabled": True,
            }
        }
    )

    provider: str | None = Field(default=None, min_length=1, max_length=64)
    model_name: str | None = Field(default=None, min_length=1, max_length=128)
    tier: int | None = Field(default=None, ge=1, le=5)
    input_cost_per_1k: float | None = Field(default=None, ge=0.0)
    output_cost_per_1k: float | None = Field(default=None, ge=0.0)
    api_key_env_var: str | None = Field(default=None, max_length=128)
    is_enabled: bool | None = None


class LLMDefaultModelRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"example": {"model_id": "anthropic/claude-haiku-5-5"}})

    model_id: str = Field(min_length=1, max_length=128)


class LLMSettingsPatch(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "llm_retry_count": 2,
                "llm_retry_backoff_seconds": 0.2,
                "llm_fallback_models": [],
                "llm_fallback_on": ["timeout", "rate_limit", "server_error", "auth_error", "invalid_output"],
            }
        }
    )

    llm_retry_count: int | None = Field(default=None, ge=0, le=10)
    llm_retry_backoff_seconds: float | None = Field(default=None, ge=0.0, le=60.0)
    llm_fallback_models: list[str] | None = None
    llm_fallback_on: list[str] | None = None


class AssistantChatRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "assistant": "general",
                "message": "Hello! Remember my name is Diego.",
            }
        }
    )

    assistant: str = Field(default="general", pattern="^(general|personalised|calendar|task)$")
    message: str = Field(min_length=1, max_length=10000)
    conversation_id: str | None = None
    model_id: str | None = None


class WorkspaceRootRequest(BaseModel):
    path: str = Field(min_length=1, max_length=1000)


class RagIndexRequest(BaseModel):
    repair: bool = False
    model_config = ConfigDict(json_schema_extra={"example": {"folder": "."}})

    folder: str = Field(default=".", min_length=1, max_length=500)


class RagQualityCase(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    expected_sources: list[str] = Field(min_length=1, max_length=20)


class RagQualitySet(BaseModel):
    cases: list[RagQualityCase] = Field(min_length=1, max_length=100)


class RagAskRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "question": "What is the vendor cap for the Orion warehouse cutover?",
                "top_k": 4,
            }
        }
    )

    question: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=4, ge=1, le=20)
    model_id: str | None = None


class MeetingAnalyzeRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "thread_id": "demo-meeting-1",
                "transcript": (
                    "Meera: Today we finalize Orion warehouse cutover.\n"
                    "Raj: Action: Prepare vendor cap sheet before Friday.\n"
                    "Meera: Action: Review Beacon pilot checklist."
                ),
            }
        }
    )

    transcript: str | None = Field(default=None, min_length=1, max_length=20000)
    transcript_path: str | None = Field(default=None, min_length=1, max_length=1000)
    thread_id: str | None = None
    model_id: str | None = None


class DraftCreateRequest(BaseModel):
    brief: str = Field(min_length=1, max_length=10000)
    model_id: str | None = None


class MeetingReplayRequest(BaseModel):
    transcript: str | None = Field(default=None, min_length=1, max_length=20000)
    model_id: str | None = None
    checkpoint_id: str | None = Field(default=None, min_length=1, max_length=128)


class MemoryFactCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "subject": "meeting_preference",
                "fact_text": "Never schedule external vendor calls on Fridays.",
                "source": "user",
                "confidence": 0.95,
            }
        }
    )

    subject: str = Field(min_length=1, max_length=250)
    fact_text: str = Field(min_length=1, max_length=2000)
    source: str = Field(default="user", min_length=1, max_length=128)
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)


class MemoryFactUpdate(BaseModel):
    expected_version: int = Field(ge=1)
    subject: str | None = Field(default=None, min_length=1, max_length=250)
    fact_text: str | None = Field(default=None, min_length=1, max_length=2000)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


# M8 completion schemas
class PolicyRuleUpdateRequest(BaseModel):
    effect: str | None = Field(default=None, pattern="^(allow|ask|deny)$")
    scope: dict[str, Any] | None = None
    reason: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None


class PolicyRuleCheckRequest(BaseModel):
    actor: str = Field(min_length=1, max_length=128)
    action: str = Field(min_length=1, max_length=128)
    effect: str = Field(pattern="^(allow|ask|deny)$")
    scope: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(default="", max_length=500)
    sample_actor: str | None = None
    sample_action: str | None = None
    sample_payload: dict[str, Any] = Field(default_factory=dict)


class RedactionScanRequest(BaseModel):
    text: str = Field(min_length=1, max_length=50000)
    source: str = Field(default="manual", min_length=1, max_length=128)


# M9 routing, custom assistants, plugins & workflow builder schemas
class RouteDispatchRequest(BaseModel):
    message: str = Field(min_length=1, max_length=10000)
    execute: bool = False
    conversation_id: str | None = None
    model_id: str | None = None


class RouteFeedbackRequest(BaseModel):
    message: str = Field(min_length=1, max_length=10000)
    predicted_assistants: list[str] = Field(default_factory=list)
    corrected_assistant: str = Field(min_length=1, max_length=128)
    note: str = Field(default="", max_length=500)


class CustomAssistantCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=2000)
    system_prompt: str = Field(default="", max_length=10000)
    routing_keywords: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    model_id: str | None = None


class CustomAssistantUpdate(BaseModel):
    description: str | None = None
    system_prompt: str | None = None
    routing_keywords: list[str] | None = None
    permissions: list[str] | None = None
    model_id: str | None = None
    is_active: bool | None = None


class PluginCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=2000)
    kind: str = Field(default="local_tool", min_length=1, max_length=64)
    endpoint: str = Field(default="", max_length=500)
    permissions: list[str] = Field(default_factory=list)
    config: dict[str, Any] = Field(default_factory=dict)


class PluginUpdate(BaseModel):
    description: str | None = None
    kind: str | None = None
    endpoint: str | None = None
    permissions: list[str] | None = None
    config: dict[str, Any] | None = None
    is_enabled: bool | None = None


class WorkflowCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=250)
    description: str = Field(default="", max_length=2000)
    definition: dict[str, Any]
    summary: str = Field(default="Initial version", max_length=500)


class WorkflowUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=250)
    description: str | None = None
    definition: dict[str, Any] | None = None
    summary: str = Field(default="Updated version", max_length=500)


class WorkflowRunRequest(BaseModel):
    input: dict[str, Any] = Field(default_factory=dict)


class WorkflowTriggerCreate(BaseModel):
    trigger_type: str = Field(pattern="^(schedule|file_change|inbox_item|calendar_event|workflow_completed)$")
    config: dict[str, Any] = Field(default_factory=dict)


class WorkflowTriggerFireRequest(BaseModel):
    trigger_type: str = Field(pattern="^(schedule|file_change|inbox_item|calendar_event|workflow_completed)$")
    payload: dict[str, Any] = Field(default_factory=dict)
    dry_run: bool = False


# M3 natural-language date parse & M10 monitoring schemas
class DateParseRequest(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    timezone: str = Field(default="UTC", min_length=1, max_length=100)


class QualityEvalCreateRequest(BaseModel):
    request_type: str = Field(min_length=1, max_length=128)
    prompt_version: str = Field(min_length=1, max_length=64)
    score: float = Field(ge=0.0, le=1.0)
    notes: str = Field(default="", max_length=500)


class CrashReportSettingsRequest(BaseModel):
    enabled: bool
