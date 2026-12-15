"""Repeatable demonstration script for Milestone 1: Foundation & Python Core."""

from __future__ import annotations

import logging
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from assistant.core.config import SettingsManager, load_settings
from assistant.core.errors import ConfigError, UnsafeReloadError
from assistant.core.logging import configure_logging
from assistant.core.models import CalendarEvent, Note
from assistant.core.observability import ObservabilitySystem


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        data_dir = tmp_path / "my_assistant_data"
        cfg_file = tmp_path / "config.toml"
        cfg_file.write_text(
            f'data_dir = "{data_dir.as_posix()}"\nlog_level = "INFO"\nlog_format = "both"\n',
            encoding="utf-8",
        )

        print("1. Loading layered settings...")
        settings = load_settings(
            config_file=cfg_file,
            env_file=None,
            environ={"OPENAI_API_KEY": "sk-demo-secret-key-123456"},
        )
        logger, scrubber = configure_logging(settings)
        obs = ObservabilitySystem(settings.observability_dir, scrubber=scrubber)
        print("   Data dir:", settings.resolved_data_dir)
        print("   Observability dir:", settings.observability_dir)

        print("2. Demonstrating typo detection...")
        bad_cfg = tmp_path / "bad_config.toml"
        bad_cfg.write_text('log_levl = "DEBUG"\n', encoding="utf-8")
        try:
            load_settings(config_file=bad_cfg, env_file=None, environ={})
        except ConfigError as exc:
            print("   Caught expected typo error:", exc)

        print("3. Demonstrating safe runtime reload vs unsafe reload...")
        manager = SettingsManager(settings, env_file=None)
        cfg_file.write_text(
            f'data_dir = "{data_dir.as_posix()}"\nlog_level = "DEBUG"\nlog_format = "both"\n',
            encoding="utf-8",
        )
        _, changed = manager.reload(environ={})
        print("   Hot-reloaded fields:", changed)

        cfg_file.write_text(
            f'data_dir = "{(tmp_path / "other").as_posix()}"\nlog_level = "DEBUG"\n',
            encoding="utf-8",
        )
        try:
            manager.reload(environ={})
        except UnsafeReloadError as exc:
            print("   Blocked unsafe reload:", exc)

        print("4. Recording an observed run with midnight flight & secret scrubbing...")
        with obs.start_run("demo", "m01_walkthrough") as run:
            flight = CalendarEvent(
                title="Red-eye flight",
                timezone="Asia/Kolkata",
                start_at=datetime(2026, 12, 15, 23, 45, tzinfo=ZoneInfo("Asia/Kolkata")),
                end_at=datetime(2026, 12, 16, 2, 15, tzinfo=ZoneInfo("Asia/Kolkata")),
            )
            note = Note(title="Trip", content="Unicode test: 🚀 café", rel_path="notes/trip.md")
            logger.info("Created flight %s with key sk-demo-secret-key-123456", flight.title)
            run.record(
                "note.created",
                cost_usd=0.0,
                metadata={"note_title": note.title, "crosses_midnight": flight.crosses_midnight},
            )
            print("   Run ID:", run.run_id)
        print("   Summary:", obs.load_run(run.run_id)["summary"])
        for h in list(logger.handlers):
            h.close()
            logger.removeHandler(h)


if __name__ == "__main__":
    main()
