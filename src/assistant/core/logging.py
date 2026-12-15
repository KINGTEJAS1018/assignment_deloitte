"""Secret-safe logging with human-readable and JSONL outputs."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from assistant.core.config import Settings
from assistant.core.models import utc_now

_TOKEN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"AIza[A-Za-z0-9_\-]{12,}"),
    re.compile(r"ghp_[A-Za-z0-9]{12,}"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{8,}"),
    re.compile(r"(?i)((?:api_key|token|secret|password)\s*[=:]\s*)['\"]?[^\s,'\"]+['\"]?"),
)

_SENSITIVE_KEYS: frozenset[str] = frozenset(
    {
        "api_key",
        "api_token",
        "authorization",
        "openai_api_key",
        "anthropic_api_key",
        "gemini_api_key",
        "password",
        "secret",
        "token",
    }
)


class SecretScrubber:
    """Scrubs known secrets, token patterns, and sensitive keys from text/dicts."""

    def __init__(self, explicit_secrets: list[str] | None = None) -> None:
        self._explicit_secrets = [s for s in (explicit_secrets or []) if len(s) >= 4]

    def update_secrets(self, explicit_secrets: list[str]) -> None:
        self._explicit_secrets = [s for s in explicit_secrets if len(s) >= 4]

    def scrub_text(self, text: str) -> str:
        result = text
        for secret in self._explicit_secrets:
            if secret in result:
                result = result.replace(secret, "[REDACTED]")
        for pattern in _TOKEN_PATTERNS:
            if pattern.groups >= 1:
                result = pattern.sub(r"\1[REDACTED]", result)
            else:
                result = pattern.sub("[REDACTED]", result)
        return result

    def scrub_value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.scrub_text(value)
        if isinstance(value, dict):
            cleaned: dict[str, Any] = {}
            for k, v in value.items():
                if str(k).lower() in _SENSITIVE_KEYS and v is not None:
                    cleaned[k] = "[REDACTED]"
                else:
                    cleaned[k] = self.scrub_value(v)
            return cleaned
        if isinstance(value, list):
            return [self.scrub_value(item) for item in value]
        if isinstance(value, tuple):
            return [self.scrub_value(item) for item in value]
        return value


class _RedactingFilter(logging.Filter):
    def __init__(self, scrubber: SecretScrubber) -> None:
        super().__init__()
        self._scrubber = scrubber

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._scrubber.scrub_text(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = self._scrubber.scrub_value(record.args)
            elif isinstance(record.args, tuple):
                record.args = tuple(self._scrubber.scrub_value(a) for a in record.args)
        return True


class _JsonLineFormatter(logging.Formatter):
    def __init__(self, scrubber: SecretScrubber) -> None:
        super().__init__()
        self._scrubber = scrubber

    def format(self, record: logging.LogRecord) -> str:
        now = utc_now()
        payload: dict[str, Any] = {
            "timestamp": now.isoformat(),
            "timestamp_unix": round(now.timestamp(), 6),
            "level": record.levelname,
            "logger": record.name,
            "message": self._scrubber.scrub_text(record.getMessage()),
        }
        if record.exc_info:
            payload["exception"] = self._scrubber.scrub_text(
                self.formatException(record.exc_info)
            )
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(
    settings: Settings,
    *,
    scrubber: SecretScrubber | None = None,
    logger_name: str = "assistant",
) -> tuple[logging.Logger, SecretScrubber]:
    """Configure secret-safe human and/or JSONL logging for the assistant."""
    settings.ensure_data_dirs()
    active_scrubber = scrubber or SecretScrubber(settings.secret_values())
    active_scrubber.update_secrets(settings.secret_values())

    logger = logging.getLogger(logger_name)
    logger.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))
    logger.propagate = False

    # Close and clear existing handlers cleanly (safe on Windows & runtime reload)
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)

    redact_filter = _RedactingFilter(active_scrubber)

    if settings.log_format in ("human", "both"):
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(
            logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
        )
        console_handler.addFilter(redact_filter)
        logger.addHandler(console_handler)

    if settings.log_format in ("json", "both"):
        log_file = settings.logs_dir / "assistant.jsonl"
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setFormatter(_JsonLineFormatter(active_scrubber))
        file_handler.addFilter(redact_filter)
        logger.addHandler(file_handler)

    return logger, active_scrubber
