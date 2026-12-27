import json
import logging
import re
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler

from assistant.config import Settings

_SECRET_PATTERN = re.compile(
    r"(?i)\b(password|passwd|secret|token|api[_-]?key|authorization)"
    r"\b\s*([=:]\s*|\s+)([^\s,;]+)"
)

_BEARER_PATTERN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")


def redact_sensitive_data(message: str) -> str:
    """Replace common credentials in log messages."""
    message = _SECRET_PATTERN.sub(
        lambda match: f"{match.group(1)}=[REDACTED]",
        message,
    )
    return _BEARER_PATTERN.sub("Bearer [REDACTED]", message)


class RedactionFilter(logging.Filter):
    """Redact sensitive values before a log record is written."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact_sensitive_data(record.getMessage())
        record.args = ()
        return True


class JSONFormatter(logging.Formatter):
    """Format log records as structured JSON."""

    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            "timestamp": datetime.fromtimestamp(
                record.created, timezone.utc
            ).isoformat(),
            "timestamp_unix": round(record.created, 6),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        run_id = getattr(record, "run_id", None)
        if run_id:
            log_entry["run_id"] = run_id

        if record.exc_info:
            log_entry["exception"] = redact_sensitive_data(
                self.formatException(record.exc_info)
            )

        return json.dumps(log_entry)


def configure_logging(settings: Settings) -> logging.Logger:
    """Configure the application's persistent structured logger."""

    log_dir = settings.data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger("assistant")
    logger.setLevel(settings.log_level)
    logger.propagate = False

    # Prevent duplicate handlers if configuration is called again.
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
        handler.close()

    handler = RotatingFileHandler(
        log_dir / "app.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )

    handler.setFormatter(JSONFormatter())
    handler.addFilter(RedactionFilter())

    logger.addHandler(handler)
    return logger
