"""Simple Alembic migration helpers for SQLite databases."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_ALEMBIC_INI = _PROJECT_ROOT / "alembic.ini"
_ALEMBIC_DIR = _PROJECT_ROOT / "alembic"


def _make_config(db_path: Path | str) -> tuple[Config, str]:
    path = Path(db_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    url = f"sqlite:///{path.as_posix()}"
    cfg = Config(str(_ALEMBIC_INI))
    cfg.set_main_option("script_location", str(_ALEMBIC_DIR))
    cfg.set_main_option("sqlalchemy.url", url)
    cfg.attributes["skip_logging_config"] = True
    return cfg, url


def upgrade_db(db_path: Path | str, revision: str = "head") -> str | None:
    """Apply Alembic migrations up to `revision` and return the active revision ID."""
    cfg, url = _make_config(db_path)
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, revision)
            return MigrationContext.configure(conn).get_current_revision()
    finally:
        engine.dispose()


def downgrade_db(db_path: Path | str, revision: str) -> str | None:
    """Roll back Alembic migrations to `revision` and return the active revision ID."""
    cfg, url = _make_config(db_path)
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.downgrade(cfg, revision)
            return MigrationContext.configure(conn).get_current_revision()
    finally:
        engine.dispose()


def current_revision(db_path: Path | str) -> str | None:
    """Return the active Alembic revision ID for `db_path`."""
    _, url = _make_config(db_path)
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            return MigrationContext.configure(conn).get_current_revision()
    finally:
        engine.dispose()
