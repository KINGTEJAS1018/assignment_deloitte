"""Core foundation modules: settings, domain models, logging, and observability."""

from assistant.core.config import (
    HOT_RELOADABLE_FIELDS,
    RESTART_REQUIRED_FIELDS,
    Settings,
    SettingsManager,
)
from assistant.core.errors import (
    AssistantError,
    ConfigError,
    SecretMissingError,
    UnsafeReloadError,
)
from assistant.core.logging import SecretScrubber, configure_logging
from assistant.core.models import (
    CalendarEvent,
    Conversation,
    DomainModel,
    Message,
    Note,
    RunStatus,
    Task,
    TaskStatus,
    load_versioned_model,
    register_upcaster,
)
from assistant.core.observability import ObservabilityEvent, ObservabilitySystem, RunScope

__all__ = [
    "AssistantError",
    "CalendarEvent",
    "ConfigError",
    "Conversation",
    "DomainModel",
    "HOT_RELOADABLE_FIELDS",
    "Message",
    "Note",
    "ObservabilityEvent",
    "ObservabilitySystem",
    "RESTART_REQUIRED_FIELDS",
    "RunScope",
    "RunStatus",
    "SecretMissingError",
    "SecretScrubber",
    "Settings",
    "SettingsManager",
    "Task",
    "TaskStatus",
    "UnsafeReloadError",
    "configure_logging",
    "load_versioned_model",
    "register_upcaster",
]
