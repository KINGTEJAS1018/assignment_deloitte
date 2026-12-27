"""Application entrypoint for `uvicorn main:app --reload`."""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager, suppress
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
from assistant.jobs import (
    CacheService,
    JobQueueService,
    LiveProgressFeed,
    SchedulerService,
    UploadService,
)
from assistant.llm import AssistantOrchestrator, LLMGateway, ModelRegistryService
from assistant.logging_setup import configure_logging
from assistant.observability import RunTracker
from assistant.services import (
    CalendarService,
    EventHookBus,
    NoteService,
    TaskService,
    WorkspaceBoundary,
)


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
    """Wire M1 settings/observability, M2 async SQLite + Alembic, M3 API, M4 worker, and M5 LLM gateway."""
    dotenv = _read_dotenv(Path(".env"))
    for k, v in dotenv.items():
        os.environ.setdefault(k, v)
    env = {**dotenv, **os.environ}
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
    session_factory = create_session_factory(engine)
    repo = AssistantRepository(session_factory)
    hooks = EventHookBus(repo)
    hooks.register(
        "local_logger",
        lambda event_type, payload: logger.info("Hook %s: %s", event_type, payload),
    )

    feed = LiveProgressFeed()
    job_queue = JobQueueService(session_factory, mgr, feed, tracker)
    scheduler = SchedulerService(session_factory, job_queue, feed)
    boundary = WorkspaceBoundary(settings.allowed_workspaces)
    uploads = UploadService(session_factory, boundary, mgr, feed)
    cache = CacheService(session_factory)
    registry = ModelRegistryService(session_factory, mgr)
    gateway = LLMGateway(session_factory, mgr, registry, run_tracker=tracker)
    orchestrator = AssistantOrchestrator(
        gateway,
        repo,
        CalendarService(repo, hooks),
        TaskService(repo, hooks),
        NoteService(repo),
    )

    async def _worker_loop() -> None:
        while True:
            with suppress(Exception):
                await scheduler.tick()
                await job_queue.run_pending_once()
            await asyncio.sleep(1.0)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await load_lumora_seed_data(repo)
        await registry.seed_defaults()
        await job_queue.recover_interrupted()
        worker_task = asyncio.create_task(_worker_loop())
        try:
            yield
        finally:
            worker_task.cancel()
            with suppress(asyncio.CancelledError):
                await worker_task
            await engine.dispose()

    return create_app(
        mgr,
        repo,
        db_path=db_path,
        hooks=hooks,
        tracker=tracker,
        feed=feed,
        job_queue=job_queue,
        scheduler=scheduler,
        uploads=uploads,
        cache=cache,
        model_registry=registry,
        llm_gateway=gateway,
        orchestrator=orchestrator,
        lifespan=lifespan,
    )


app = create_default_app()
