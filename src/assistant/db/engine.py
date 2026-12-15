"""SQLite async engine construction and connection-level safety settings."""

from pathlib import Path
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


def sqlite_url(database: Path | str) -> str:
    """Return an async SQLite URL for a filesystem path or existing URL."""
    value = str(database)
    if value.startswith("sqlite+"):
        return value
    path = Path(value).expanduser().resolve()
    return f"sqlite+aiosqlite:///{path.as_posix()}"


def create_database_engine(
    database: Path | str,
    *,
    echo: bool = False,
    connect_args: dict[str, Any] | None = None,
) -> AsyncEngine:
    """Create an async SQLite engine; does not create tables or run migrations."""
    engine = create_async_engine(
        sqlite_url(database),
        echo=echo,
        connect_args=connect_args or {"timeout": 5.0},
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _configure_sqlite(dbapi_connection: Any, _connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    return engine
