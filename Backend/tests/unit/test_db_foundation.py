from pathlib import Path

import pytest
from sqlalchemy import text

from assistant.db import create_database_engine, create_session_factory, sqlite_url


def test_sqlite_url_resolves_path(tmp_path: Path) -> None:
    assert sqlite_url(tmp_path / "assistant.db").startswith("sqlite+aiosqlite:///")


def test_existing_async_sqlite_url_is_preserved() -> None:
    url = "sqlite+aiosqlite:///./test.db"
    assert sqlite_url(url) == url


@pytest.mark.asyncio
async def test_engine_enables_foreign_keys_and_busy_timeout(tmp_path: Path) -> None:
    engine = create_database_engine(tmp_path / "test.db")
    try:
        async with engine.connect() as connection:
            fk = await connection.scalar(text("PRAGMA foreign_keys"))
            timeout = await connection.scalar(text("PRAGMA busy_timeout"))
        assert fk == 1
        assert timeout == 5000
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_session_factory_creates_usable_session(tmp_path: Path) -> None:
    engine = create_database_engine(tmp_path / "test.db")
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            assert await session.scalar(text("SELECT 42")) == 42
    finally:
        await engine.dispose()
