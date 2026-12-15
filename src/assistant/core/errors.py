"""Structured application errors for the Local Desktop Assistant."""

from __future__ import annotations

from typing import Any


class AssistantError(Exception):
    """Base exception carrying a safe, machine-readable error code."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "assistant_error",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "details": self.details,
        }


class ConfigError(AssistantError):
    """Raised when configuration is invalid, misspelled, or cannot be loaded."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="config_error", details=details)


class UnsafeReloadError(ConfigError):
    """Raised when a runtime reload attempts to change restart-required settings."""

    def __init__(self, fields: list[str]) -> None:
        joined = ", ".join(sorted(fields))
        super().__init__(
            f"Cannot reload restart-required setting(s) while running: {joined}. "
            "Restart the application to apply these changes.",
            details={"restart_required_fields": sorted(fields)},
        )
        self.code = "unsafe_reload"


class SecretMissingError(ConfigError):
    """Raised when a required secret or API key is missing from the environment."""

    def __init__(self, env_var: str) -> None:
        super().__init__(
            f"Required secret '{env_var}' is not set. "
            f"Set {env_var} in your environment or .env file.",
            details={"missing_env_var": env_var},
        )
        self.code = "secret_missing"
