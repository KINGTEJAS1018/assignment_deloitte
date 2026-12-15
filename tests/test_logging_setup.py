import json

from assistant.config import Settings
from assistant.logging_setup import configure_logging


def test_logs_are_written_as_structured_json(tmp_path):
    settings = Settings.from_sources(
        environ={},
        overrides={"data_dir": tmp_path},
    )

    logger = configure_logging(settings)
    logger.info("Application started")

    for handler in logger.handlers:
        handler.flush()

    log_file = tmp_path / "logs" / "app.log"
    entry = json.loads(log_file.read_text(encoding="utf-8"))

    assert entry["level"] == "INFO"
    assert entry["logger"] == "assistant"
    assert entry["message"] == "Application started"
    assert "timestamp" in entry


def test_sensitive_values_are_redacted(tmp_path):
    settings = Settings.from_sources(
        environ={},
        overrides={"data_dir": tmp_path},
    )

    logger = configure_logging(settings)
    logger.info("api_key=supersecret123")

    for handler in logger.handlers:
        handler.flush()

    contents = (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")

    assert "supersecret123" not in contents
    assert "[REDACTED]" in contents


def test_run_id_can_be_included(tmp_path):
    settings = Settings.from_sources(
        environ={},
        overrides={"data_dir": tmp_path},
    )

    logger = configure_logging(settings)
    logger.info("Task completed", extra={"run_id": "run-123"})

    for handler in logger.handlers:
        handler.flush()

    entry = json.loads((tmp_path / "logs" / "app.log").read_text(encoding="utf-8"))

    assert entry["run_id"] == "run-123"


def test_exception_traceback_is_redacted(tmp_path):
    settings = Settings.from_sources(environ={}, overrides={"data_dir": tmp_path})
    logger = configure_logging(settings)

    try:
        raise RuntimeError("token=exception-secret")
    except RuntimeError:
        logger.exception("Operation failed")

    for handler in logger.handlers:
        handler.flush()

    contents = (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")
    assert "exception-secret" not in contents
    assert "[REDACTED]" in contents
