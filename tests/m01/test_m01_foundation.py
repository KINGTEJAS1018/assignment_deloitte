"""Automated offline tests for Milestone 1: Foundation & Python Core."""

from __future__ import annotations

import json
import logging
import shutil
from datetime import datetime
from pathlib import Path
from typing import ClassVar
from zoneinfo import ZoneInfo

import pytest

from assistant.cli import main as cli_main
from assistant.core.config import SettingsManager, load_settings
from assistant.core.errors import ConfigError, UnsafeReloadError
from assistant.core.logging import SecretScrubber, configure_logging
from assistant.core.models import (
    CalendarEvent,
    Note,
    RunStatus,
    load_versioned_model,
    register_upcaster,
)
from assistant.core.observability import ObservabilitySystem


def test_settings_precedence_order(tmp_path: Path) -> None:
    cfg = tmp_path / "config.toml"
    cfg.write_text('log_level = "WARNING"\nrate_limit_per_minute = 30\n', encoding="utf-8")

    env_file = tmp_path / ".env"
    env_file.write_text("ASSISTANT_LOG_LEVEL=ERROR\nASSISTANT_RATE_LIMIT_PER_MINUTE=45\n", encoding="utf-8")

    # Process env overrides .env & config.toml; CLI overrides env; run_overrides wins all.
    settings = load_settings(
        config_file=cfg,
        env_file=env_file,
        environ={"ASSISTANT_LOG_LEVEL": "INFO"},
        cli_overrides={"rate_limit_per_minute": 100},
        run_overrides={"log_level": "DEBUG"},
    )
    assert settings.log_level == "DEBUG"
    assert settings.rate_limit_per_minute == 100


def test_settings_typo_raises_clear_error_with_suggestion(tmp_path: Path) -> None:
    cfg = tmp_path / "config.toml"
    cfg.write_text('log_levl = "DEBUG"\n', encoding="utf-8")

    with pytest.raises(ConfigError) as exc_info:
        load_settings(config_file=cfg, env_file=None, environ={})

    msg = str(exc_info.value)
    assert "log_levl" in msg
    assert "log_level" in msg


def test_runtime_reload_safe_vs_restart_required(tmp_path: Path, isolated_data_dir: Path) -> None:
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        f'data_dir = "{isolated_data_dir.as_posix()}"\nlog_level = "INFO"\nrate_limit_per_minute = 60\n',
        encoding="utf-8",
    )

    initial = load_settings(config_file=cfg, env_file=None, environ={})
    logger, scrubber = configure_logging(initial)
    manager = SettingsManager(initial, env_file=None)
    manager.on_reload(lambda updated: configure_logging(updated, scrubber=scrubber))

    assert logger.level == logging.INFO

    # Safe change applies immediately without restart
    cfg.write_text(
        f'data_dir = "{isolated_data_dir.as_posix()}"\nlog_level = "DEBUG"\nrate_limit_per_minute = 120\n',
        encoding="utf-8",
    )
    updated, changed = manager.reload(environ={})
    assert "log_level" in changed
    assert "rate_limit_per_minute" in changed
    assert updated.rate_limit_per_minute == 120
    assert logger.level == logging.DEBUG

    # Unsafe change (data_dir) is rejected and active settings remain untouched
    other_dir = tmp_path / "external_drive_data"
    cfg.write_text(
        f'data_dir = "{other_dir.as_posix()}"\nlog_level = "DEBUG"\n',
        encoding="utf-8",
    )
    with pytest.raises(UnsafeReloadError) as exc_info:
        manager.reload(environ={})
    assert "data_dir" in str(exc_info.value)
    assert manager.current.resolved_data_dir == isolated_data_dir.resolve()


def test_relocating_data_dir_preserves_observability_and_relative_notes(tmp_path: Path) -> None:
    drive_a = tmp_path / "drive_a"
    drive_b = tmp_path / "drive_b"

    s1 = load_settings(env_file=None, environ={"ASSISTANT_DATA_DIR": str(drive_a)})
    s1.ensure_data_dirs()
    obs1 = ObservabilitySystem(s1.observability_dir)
    with obs1.start_run("notes", "save_note") as run:
        note = Note(title="Travel", content="Pack adapters", rel_path="notes/travel.md")
        note_file = s1.resolved_data_dir / note.rel_path
        note_file.parent.mkdir(parents=True, exist_ok=True)
        note_file.write_text(note.model_dump_json(), encoding="utf-8")
        run_id = run.run_id

    # Move data folder to external drive B
    shutil.move(str(drive_a), str(drive_b))

    s2 = load_settings(env_file=None, environ={"ASSISTANT_DATA_DIR": str(drive_b)})
    obs2 = ObservabilitySystem(s2.observability_dir)
    loaded_run = obs2.load_run(run_id)
    assert loaded_run is not None
    assert loaded_run["summary"]["status"] == "succeeded"

    moved_note = Note.model_validate_json(
        (s2.resolved_data_dir / "notes/travel.md").read_text(encoding="utf-8")
    )
    assert moved_note.title == "Travel"


def test_late_night_flight_event_crossing_midnight() -> None:
    tz = ZoneInfo("Asia/Kolkata")
    event = CalendarEvent(
        title="Late-night flight",
        timezone="Asia/Kolkata",
        start_at=datetime(2026, 12, 15, 23, 30, tzinfo=tz),
        end_at=datetime(2026, 12, 16, 2, 15, tzinfo=tz),
    )
    assert event.crosses_midnight is True
    assert event.duration.total_seconds() == 2 * 3600 + 45 * 60

    with pytest.raises(ValueError, match="must not precede"):
        CalendarEvent(
            title="Invalid",
            timezone="UTC",
            start_at=datetime(2026, 12, 16, 2, 0),
            end_at=datetime(2026, 12, 16, 1, 0),
        )


def test_utf8_odd_characters_and_schema_upcasting(isolated_data_dir: Path) -> None:
    odd_text = "Café 🚀 — naïve résumé 中文 العربية ∑∞ \n\t line2"
    obs = ObservabilitySystem(isolated_data_dir / "observability")
    with obs.start_run("chat", "paste_message") as run:
        run.record("message.received", metadata={"preview": odd_text})
        run_id = run.run_id

    loaded = obs.load_run(run_id)
    assert loaded is not None
    assert any(e["metadata"].get("preview") == odd_text for e in loaded["events"])

    # Simulate loading an older v0 Note payload via upcaster
    class NoteV2(Note):
        CURRENT_SCHEMA_VERSION: ClassVar[int] = 2
        archived: bool = False

    @register_upcaster("NoteV2", 1)
    def _upcast_note_v1_to_v2(data: dict) -> dict:
        data = dict(data)
        data["schema_version"] = 2
        data.setdefault("archived", False)
        return data

    legacy_payload = {"schema_version": 1, "title": "Old Note", "content": odd_text}
    migrated = load_versioned_model(NoteV2, legacy_payload)
    assert migrated.schema_version == 2
    assert migrated.archived is False
    assert migrated.content == odd_text


def test_secrets_are_never_exposed_in_logs_or_observability(isolated_data_dir: Path) -> None:
    secret_key = "sk-super-secret-test-key-987654321"
    secret_token = "my-private-local-token-xyz"
    settings = load_settings(
        env_file=None,
        environ={
            "ASSISTANT_DATA_DIR": str(isolated_data_dir),
            "ASSISTANT_API_TOKEN": secret_token,
            "OPENAI_API_KEY": secret_key,
            "ASSISTANT_LOG_FORMAT": "json",
        },
    )
    assert secret_key not in json.dumps(settings.safe_summary())
    assert secret_token not in json.dumps(settings.safe_summary())

    logger, scrubber = configure_logging(settings)
    logger.info("Using token %s and key %s", secret_token, secret_key)

    obs = ObservabilitySystem(settings.observability_dir, scrubber=scrubber)
    with pytest.raises(RuntimeError):
        with obs.start_run("llm", "call_provider") as run:
            run.record(
                "request.sent",
                cost_usd=0.0012,
                metadata={"authorization": f"Bearer {secret_token}", "api_key": secret_key},
            )
            raise RuntimeError(f"Auth failed with key {secret_key}")

    log_text = (settings.logs_dir / "assistant.jsonl").read_text(encoding="utf-8")
    assert secret_key not in log_text
    assert secret_token not in log_text
    assert "[REDACTED]" in log_text

    runs = obs.list_runs()
    assert len(runs) == 1
    assert runs[0]["status"] == RunStatus.FAILED.value
    assert runs[0]["total_cost_usd"] == pytest.approx(0.0012)
    run_data = obs.load_run(runs[0]["run_id"])
    serialized_obs = json.dumps(run_data)
    assert secret_key not in serialized_obs
    assert secret_token not in serialized_obs


def test_cli_paths_and_runs_commands(
    isolated_data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli_main(["--data-dir", str(isolated_data_dir), "paths"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert Path(out["data_dir"]) == isolated_data_dir.resolve()
    assert Path(out["observability_dir"]).exists()


@pytest.mark.parametrize(
    "bad_dir",
    [
        "C:\\Windows",
        "C:\\Windows\\System32",
        "C:\\Program Files\\Assistant",
        "/etc/assistant",
        "/",
    ],
)
def test_protected_os_dirs_rejected(bad_dir: str) -> None:
    with pytest.raises(ConfigError, match="Protected|root"):
        load_settings(cli_overrides={"data_dir": Path(bad_dir)})


def test_unix_timestamps_in_logs_and_observability(isolated_data_dir: Path) -> None:
    settings = load_settings(
        env_file=None,
        environ={
            "ASSISTANT_DATA_DIR": str(isolated_data_dir),
            "ASSISTANT_LOG_FORMAT": "json",
        },
    )
    logger, scrubber = configure_logging(settings, logger_name="assistant.test_unix")
    obs = ObservabilitySystem(settings.observability_dir, scrubber=scrubber)
    logger.info("UNIX timestamp verification event")
    with obs.start_run("api", "check_timestamps") as scope:
        scope.record("step_ok")

    log_records = [
        json.loads(line)
        for line in (settings.logs_dir / "assistant.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    assert log_records
    assert isinstance(log_records[-1]["timestamp_unix"], float)
    assert log_records[-1]["timestamp_unix"] > 1_700_000_000

    runs = obs.list_runs()
    assert len(runs) == 1
    assert isinstance(runs[0]["started_at_unix"], float)
    assert isinstance(runs[0]["finished_at_unix"], float)
    assert runs[0]["finished_at_unix"] >= runs[0]["started_at_unix"]

    run_data = obs.load_run(runs[0]["run_id"])
    assert run_data is not None
    assert all(isinstance(ev["timestamp_unix"], float) for ev in run_data["events"])


def test_seed_data_world_timezone_utf8_and_fake_secrets() -> None:
    """Offline check aligned with seed_data_info.pdf (Meera Iyer / Lumora / March 2026)."""
    ist = ZoneInfo("Asia/Kolkata")
    beacon_sync = CalendarEvent(
        id="evt-beacon-ist",
        title="Helio Foods Beacon Pilot Handover",
        start_at=datetime(2026, 3, 4, 23, 0, tzinfo=ist),
        end_at=datetime(2026, 3, 5, 1, 0, tzinfo=ist),
        timezone="Asia/Kolkata",
    )
    assert beacon_sync.duration.total_seconds() == 7200
    assert beacon_sync.crosses_midnight is True

    mixed_note = Note(
        id="note-alpha-mix",
        title="Lumora Alpha Handoff",
        content="Orion warehouse cutover: कल सुबह 9:30 IST तक checklist भेजना है (₹45,000 vendor cap).",
        rel_path="notes/alpha-handoff.md",
    )
    assert "कल सुबह" in mixed_note.content

    fake_key = "sk-lumoraFakeSyntheticKey9876543210"
    scrubber = SecretScrubber([fake_key])
    cleaned = scrubber.scrub_text(f"Export using key {fake_key} for Meera Iyer")
    assert fake_key not in cleaned
    assert "[REDACTED]" in cleaned
