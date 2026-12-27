import json
import asyncio

import httpx
import pytest

from assistant.api import create_app
from assistant.config import Settings, SettingsManager
from assistant.db import AssistantRepository, create_database_engine, create_session_factory
from assistant.logging_setup import configure_logging
from assistant.observability import RunTracker


@pytest.mark.asyncio
async def test_system_settings_are_authenticated_and_update_only_runtime_limits(tmp_path):
    settings = Settings.from_sources(environ={}, overrides={"data_dir": tmp_path})
    manager = SettingsManager(settings)
    engine = create_database_engine(tmp_path / "assistant.db")
    repo = AssistantRepository(create_session_factory(engine))
    url = "/api/v1/system/settings"
    headers = {"Authorization": f"Bearer {settings.api_token}"}

    transport = httpx.ASGITransport(app=create_app(manager, repo))
    async with httpx.AsyncClient(transport=transport, base_url='http://testserver') as client:
        assert (await client.get(url)).status_code == 403
        assert (await client.patch(url, json={"max_concurrent_jobs": 4})).status_code == 403
        initial = await client.get(url, headers=headers)
        assert initial.status_code == 200
        assert settings.api_token not in initial.text
        assert "api_token" in initial.json()["restart_required"]
        invalid = await client.patch(
            url, headers=headers, json={"api_port": 8001, "max_concurrent_jobs": 4}
        )
        assert invalid.status_code == 422
        assert manager.current == settings
        updated = await client.patch(url, headers=headers, json={"max_concurrent_jobs": 4})
        assert updated.status_code == 200
        assert updated.json()["values"]["max_concurrent_jobs"] == 4
        assert updated.json()["changes_persist_on_restart"] is False
        assert (await client.get(url, headers=headers)).json() == updated.json()
    await engine.dispose()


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
