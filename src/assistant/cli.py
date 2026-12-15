"""Minimal CLI for inspecting paths, config, and observability runs (expanded in M10)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from assistant.core.config import load_settings
from assistant.core.observability import ObservabilitySystem


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="assistant",
        description="Local Desktop Assistant — foundation CLI",
    )
    parser.add_argument("--config", type=Path, default=None, help="Path to config.toml/json")
    parser.add_argument("--data-dir", type=Path, default=None, help="Override local data directory")

    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("paths", help="Show resolved local data, log, and observability paths")
    sub.add_parser("config", help="Show active settings (secrets redacted)")
    runs_cmd = sub.add_parser("runs", help="List recent observability runs")
    runs_cmd.add_argument("--limit", type=int, default=10)

    args = parser.parse_args(argv)
    cli_overrides = {"data_dir": args.data_dir} if args.data_dir else None
    settings = load_settings(config_file=args.config, cli_overrides=cli_overrides)
    settings.ensure_data_dirs()

    if args.command == "paths":
        print(
            json.dumps(
                {
                    "data_dir": str(settings.resolved_data_dir),
                    "logs_dir": str(settings.logs_dir),
                    "observability_dir": str(settings.observability_dir),
                },
                indent=2,
            )
        )
        return 0

    if args.command == "config":
        print(json.dumps(settings.safe_summary(), indent=2))
        return 0

    if args.command == "runs":
        obs = ObservabilitySystem(settings.observability_dir)
        print(json.dumps(obs.list_runs(limit=args.limit), indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
