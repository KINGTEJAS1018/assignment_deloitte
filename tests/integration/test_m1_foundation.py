import json

from assistant.config import Settings
from assistant.logging_setup import configure_logging
from assistant.observability import RunTracker


def test_logging_and_run_tracking_share_configured_local_data_dir(tmp_path):
    settings = Settings.from_sources(environ={}, overrides={"data_dir": tmp_path})
    logger = configure_logging(settings)
    tracker = RunTracker(settings)

    with tracker.track(cost=0.002) as run:
        logger.info("integration run", extra={"run_id": run.run_id})

    log_path = tmp_path / "logs" / "app.log"
    run_path = tmp_path / "runs" / "runs.jsonl"
    log_entry = json.loads(log_path.read_text().splitlines()[-1])
    run_entry = json.loads(run_path.read_text().splitlines()[-1])

    assert log_entry["run_id"] == run_entry["run_id"]
    assert run_entry["status"] == "completed"
    assert run_entry["cost"] == 0.002
