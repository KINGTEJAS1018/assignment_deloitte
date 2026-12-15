"""Additional offline tests verifying M1 gap closures."""

from __future__ import annotations

import json
import pytest

from assistant.config import ConfigurationError, Settings
from assistant.logging_setup import configure_logging
from assistant.observability import RunTracker


@pytest.mark.parametrize(
    "bad_dir",
    [
        "C:\\Windows",
        "C:\\Windows\\System32",
        "C:\\Program Files\\App",
        "/etc/assistant",
        "/",
    ],
)
def test_protected_os_directories_are_rejected(bad_dir: str) -> None:
    with pytest.raises(ConfigurationError, match="Protected|root"):
        Settings.from_sources(environ={}, overrides={"data_dir": bad_dir})


def test_unix_timestamps_and_custom_run_id(tmp_path) -> None:
    settings = Settings.from_sources(environ={}, overrides={"data_dir": tmp_path})
    logger = configure_logging(settings)
    tracker = RunTracker(settings)

    with tracker.track(cost=0.001, run_id="http-corr-001") as run:
        logger.info("Check unix timestamp", extra={"run_id": run.run_id})

    log_entry = json.loads((tmp_path / "logs" / "app.log").read_text(encoding="utf-8").splitlines()[-1])
    run_entry = json.loads((tmp_path / "runs" / "runs.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert isinstance(log_entry["timestamp_unix"], float)
    assert isinstance(run_entry["started_at_unix"], float)
    assert isinstance(run_entry["finished_at_unix"], float)
    assert run_entry["run_id"] == "http-corr-001"


def test_unknown_env_var_and_typo_suggestion() -> None:
    with pytest.raises(ConfigurationError, match="ASSISTANT_LOG_LEVEL"):
        Settings.from_sources(environ={"ASSISTANT_LOG_LEVL": "DEBUG"})

    with pytest.raises(ConfigurationError, match="log_level"):
        Settings.from_sources(environ={}, overrides={"log_levl": "DEBUG"})
