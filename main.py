"""Application entrypoint for `uvicorn main:app --reload`."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from assistant.api import create_app
from assistant.config import Settings, SettingsManager
from assistant.db import (
    AssistantRepository,
    create_database_engine,
    create_session_factory,
    upgrade_db,
)
from assistant.db.seed import load_lumora_seed_data
from assistant.logging_setup import configure_logging
from assistant.observability import RunTracker
from assistant.services import EventHookBus


def _read_dotenv(path: Path) -> dict[str, str]:
    """Read optional local .env key=value pairs without overriding shell env."""
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        k, v = stripped.split("=", 1)
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


def create_default_app() -> FastAPI:
    """Wire M1 settings/observability, M2 async SQLite + Alembic, and M3 FastAPI."""
    env = {**_read_dotenv(Path(".env")), **os.environ}
    env.setdefault("ASSISTANT_DATA_DIR", str(Path("./data").resolve()))

    data_dir = Path(env["ASSISTANT_DATA_DIR"]).expanduser().resolve()
    workspace = data_dir / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    env.setdefault("ASSISTANT_ALLOWED_WORKSPACES", str(workspace))

    cfg_path = Path("config.toml") if Path("config.toml").is_file() else None
    settings = Settings.from_sources(config_file=cfg_path, environ=env)
    mgr = SettingsManager(settings, config_file=cfg_path, environ=env)

    logger = configure_logging(settings)
    tracker = RunTracker(settings)

    db_path = settings.data_dir / "assistant.db"
    upgrade_db(db_path)

    engine = create_database_engine(db_path)
    repo = AssistantRepository(create_session_factory(engine))
    hooks = EventHookBus(repo)
    hooks.register(
        "local_logger",
        lambda event_type, payload: logger.info("Hook %s: %s", event_type, payload),
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await load_lumora_seed_data(repo)
        yield
        await engine.dispose()

    return create_app(
        mgr,
        repo,
        db_path=db_path,
        hooks=hooks,
        tracker=tracker,
        lifespan=lifespan,
    )


app = create_default_app()
