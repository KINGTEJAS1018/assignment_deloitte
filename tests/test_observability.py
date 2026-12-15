import json

import pytest

from assistant.config import Settings
from assistant.observability import RunTracker


def test_successful_run_is_recorded(tmp_path):
    settings = Settings.from_sources(
        environ={},
        overrides={"data_dir": tmp_path},
    )
    tracker = RunTracker(settings)

    with tracker.track(cost=0.01) as run:
        run_id = run.run_id

    records = (tmp_path / "runs" / "runs.jsonl").read_text()
    record = json.loads(records.strip())

    assert record["run_id"] == run_id
    assert record["status"] == "completed"
    assert record["cost"] == 0.01
    assert record["duration_seconds"] >= 0


def test_failed_run_is_recorded_and_exception_propagates(tmp_path):
    settings = Settings.from_sources(
        environ={},
        overrides={"data_dir": tmp_path},
    )
    tracker = RunTracker(settings)

    with pytest.raises(RuntimeError):
        with tracker.track():
            raise RuntimeError("Something failed")

    records = (tmp_path / "runs" / "runs.jsonl").read_text()
    record = json.loads(records.strip())

    assert record["status"] == "failed"
    assert record["cost"] is None


def test_run_record_contains_finished_timestamp_and_unique_ids(tmp_path):
    settings = Settings.from_sources(environ={}, overrides={"data_dir": tmp_path})
    tracker = RunTracker(settings)

    with tracker.track():
        pass
    with tracker.track():
        pass

    records = [
        json.loads(line)
        for line in (tmp_path / "runs" / "runs.jsonl").read_text().splitlines()
    ]
    assert len(records) == 2
    assert records[0]["run_id"] != records[1]["run_id"]
    assert all(record["finished_at"] for record in records)
    assert all(record["started_at"] for record in records)
