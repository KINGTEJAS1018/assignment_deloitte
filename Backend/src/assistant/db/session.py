"""Async SQLAlchemy session factory helpers."""

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Build sessions with explicit transaction ownership by callers."""
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
