"""Structured application errors shared across data, service, and API layers."""

from __future__ import annotations

from typing import Any


class AssistantError(Exception):
    """Base error carrying a safe machine-readable code."""

    status_code: int = 400

    def __init__(
        self,
        message: str,
        *,
        code: str = "assistant_error",
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.details = details or {}


class NotFoundError(AssistantError):
    status_code = 404

    def __init__(self, entity: str, entity_id: str) -> None:
        super().__init__(
            f"{entity} '{entity_id}' was not found.",
            code="not_found",
            details={"entity": entity, "id": entity_id},
        )


class ConflictError(AssistantError):
    status_code = 409

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="conflict", details=details)


class AccessDeniedError(AssistantError):
    status_code = 403

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="access_denied", details=details)


class RateLimitError(AssistantError):
    status_code = 429

    def __init__(self, limit: int) -> None:
        super().__init__(
            f"Rate limit exceeded ({limit} requests/minute).",
            code="rate_limit_exceeded",
            details={"limit_per_minute": limit},
        )


class ExhaustedFallbacksError(AssistantError):
    status_code = 503

    def __init__(self, attempts: list[dict[str, Any]]) -> None:
        tried = ", ".join(
            f"{a['model_id']} (attempt {a['attempt']}: {a['error']})" for a in attempts
        )
        super().__init__(
            f"All LLM retries and fallback models were exhausted. Tried: {tried}",
            code="exhausted_fallbacks",
            details={"attempts": attempts},
        )
