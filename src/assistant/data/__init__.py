"""Milestone 2 Data Layer: SQLite engine, migrations, repositories, FTS5, and seed loader."""

from assistant.data.database import DatabaseManager
from assistant.data.migrations import downgrade_to, get_current_schema_version, upgrade_to
from assistant.data.repositories import (
    AssistantStore,
    MergeResult,
    RetentionPolicy,
    SearchHit,
)

__all__ = [
    "AssistantStore",
    "DatabaseManager",
    "MergeResult",
    "RetentionPolicy",
    "SearchHit",
    "downgrade_to",
    "get_current_schema_version",
    "upgrade_to",
]
