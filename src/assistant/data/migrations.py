"""Reversible, versioned SQLite schema migrations for Milestone 2."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Connection, text

from assistant.data.database import DatabaseManager


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    upgrade_fn: Callable[[Connection], None]
    downgrade_fn: Callable[[Connection], None]


def _upgrade_0001_initial(conn: Connection) -> None:
    statements = [
        """
        CREATE TABLE IF NOT EXISTS notes (
            id VARCHAR(64) PRIMARY KEY,
            schema_version INTEGER NOT NULL DEFAULT 1,
            version INTEGER NOT NULL DEFAULT 1,
            title VARCHAR(500) NOT NULL,
            content TEXT NOT NULL DEFAULT '',
            tags_json TEXT NOT NULL DEFAULT '[]',
            rel_path VARCHAR(500),
            project_ref VARCHAR(128),
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL,
            deleted_at DATETIME,
            expires_at DATETIME
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS tasks (
            id VARCHAR(64) PRIMARY KEY,
            schema_version INTEGER NOT NULL DEFAULT 1,
            version INTEGER NOT NULL DEFAULT 1,
            title VARCHAR(500) NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            status VARCHAR(32) NOT NULL DEFAULT 'open',
            priority INTEGER NOT NULL DEFAULT 3,
            due_at DATETIME,
            project_ref VARCHAR(128),
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL,
            deleted_at DATETIME,
            expires_at DATETIME
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS events (
            id VARCHAR(64) PRIMARY KEY,
            schema_version INTEGER NOT NULL DEFAULT 1,
            version INTEGER NOT NULL DEFAULT 1,
            title VARCHAR(500) NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            timezone VARCHAR(100) NOT NULL DEFAULT 'UTC',
            start_at DATETIME NOT NULL,
            end_at DATETIME NOT NULL,
            project_ref VARCHAR(128),
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL,
            deleted_at DATETIME,
            expires_at DATETIME
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS conversations (
            id VARCHAR(64) PRIMARY KEY,
            schema_version INTEGER NOT NULL DEFAULT 1,
            version INTEGER NOT NULL DEFAULT 1,
            title VARCHAR(500) NOT NULL DEFAULT 'Untitled Conversation',
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL,
            deleted_at DATETIME,
            expires_at DATETIME
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS messages (
            id VARCHAR(64) PRIMARY KEY,
            schema_version INTEGER NOT NULL DEFAULT 1,
            version INTEGER NOT NULL DEFAULT 1,
            conversation_id VARCHAR(64) NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            role VARCHAR(32) NOT NULL,
            content TEXT NOT NULL,
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL,
            deleted_at DATETIME,
            expires_at DATETIME
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS workflows (
            id VARCHAR(64) PRIMARY KEY,
            schema_version INTEGER NOT NULL DEFAULT 1,
            version INTEGER NOT NULL DEFAULT 1,
            name VARCHAR(250) NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            definition_json TEXT NOT NULL DEFAULT '{}',
            is_active BOOLEAN NOT NULL DEFAULT 1,
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL,
            deleted_at DATETIME,
            expires_at DATETIME
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS memory_facts (
            id VARCHAR(64) PRIMARY KEY,
            schema_version INTEGER NOT NULL DEFAULT 1,
            version INTEGER NOT NULL DEFAULT 1,
            subject VARCHAR(250) NOT NULL,
            fact_text TEXT NOT NULL,
            source VARCHAR(128) NOT NULL DEFAULT 'manual',
            confidence FLOAT NOT NULL DEFAULT 1.0,
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL,
            deleted_at DATETIME,
            expires_at DATETIME
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS entity_links (
            id VARCHAR(64) PRIMARY KEY,
            source_type VARCHAR(64) NOT NULL,
            source_id VARCHAR(64) NOT NULL,
            target_type VARCHAR(64) NOT NULL,
            target_id VARCHAR(64) NOT NULL,
            link_kind VARCHAR(64) NOT NULL DEFAULT 'related',
            created_at DATETIME NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS record_history (
            id VARCHAR(64) PRIMARY KEY,
            entity_type VARCHAR(64) NOT NULL,
            entity_id VARCHAR(64) NOT NULL,
            version INTEGER NOT NULL,
            operation VARCHAR(32) NOT NULL,
            snapshot_json TEXT NOT NULL,
            changed_by VARCHAR(128) NOT NULL DEFAULT 'system',
            changed_at DATETIME NOT NULL
        )
        """,
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(
            entity_type UNINDEXED,
            entity_id UNINDEXED,
            title,
            body,
            tokenize='unicode61'
        )
        """,
    ]
    for sql in statements:
        conn.execute(text(sql))


def _downgrade_0001_initial(conn: Connection) -> None:
    for table in (
        "search_fts",
        "record_history",
        "entity_links",
        "memory_facts",
        "workflows",
        "messages",
        "conversations",
        "events",
        "tasks",
        "notes",
    ):
        conn.execute(text(f"DROP TABLE IF EXISTS {table}"))


def _upgrade_0002_indexes(conn: Connection) -> None:
    statements = [
        "CREATE INDEX IF NOT EXISTS ix_messages_conversation_id ON messages(conversation_id)",
        "CREATE INDEX IF NOT EXISTS ix_entity_links_source ON entity_links(source_type, source_id)",
        "CREATE INDEX IF NOT EXISTS ix_entity_links_target ON entity_links(target_type, target_id)",
        "CREATE INDEX IF NOT EXISTS ix_record_history_entity ON record_history(entity_type, entity_id, version)",
        "CREATE INDEX IF NOT EXISTS ix_notes_retention ON notes(deleted_at, expires_at)",
        "CREATE INDEX IF NOT EXISTS ix_tasks_retention ON tasks(deleted_at, expires_at)",
        "CREATE INDEX IF NOT EXISTS ix_events_retention ON events(deleted_at, expires_at)",
        "CREATE INDEX IF NOT EXISTS ix_conversations_retention ON conversations(deleted_at, expires_at)",
    ]
    for sql in statements:
        conn.execute(text(sql))


def _downgrade_0002_indexes(conn: Connection) -> None:
    for idx in (
        "ix_conversations_retention",
        "ix_events_retention",
        "ix_tasks_retention",
        "ix_notes_retention",
        "ix_record_history_entity",
        "ix_entity_links_target",
        "ix_entity_links_source",
        "ix_messages_conversation_id",
    ):
        conn.execute(text(f"DROP INDEX IF EXISTS {idx}"))


def _upgrade_0003_note_summary_backfill(conn: Connection) -> None:
    """Add notes.summary column and backfill existing rows deterministically."""
    cols = {row[1] for row in conn.execute(text("PRAGMA table_info(notes)")).fetchall()}
    if "summary" not in cols:
        conn.execute(text("ALTER TABLE notes ADD COLUMN summary TEXT"))

    rows = conn.execute(text("SELECT id, content FROM notes WHERE summary IS NULL")).fetchall()
    for note_id, content in rows:
        first_line = (content or "").strip().splitlines()[0] if (content or "").strip() else ""
        summary = first_line[:120]
        conn.execute(
            text("UPDATE notes SET summary = :summary WHERE id = :id"),
            {"summary": summary, "id": note_id},
        )


def _downgrade_0003_note_summary_backfill(conn: Connection) -> None:
    cols = {row[1] for row in conn.execute(text("PRAGMA table_info(notes)")).fetchall()}
    if "summary" in cols:
        conn.execute(text("ALTER TABLE notes DROP COLUMN summary"))


def _upgrade_0004_m03_service_tables(conn: Connection) -> None:
    """Add recurrence columns to events plus idempotency_records and hook_deliveries tables."""
    cols = {row[1] for row in conn.execute(text("PRAGMA table_info(events)")).fetchall()}
    if "recurrence_json" not in cols:
        conn.execute(text("ALTER TABLE events ADD COLUMN recurrence_json TEXT"))
    if "exdates_json" not in cols:
        conn.execute(text("ALTER TABLE events ADD COLUMN exdates_json TEXT NOT NULL DEFAULT '[]'"))
    if "overrides_json" not in cols:
        conn.execute(text("ALTER TABLE events ADD COLUMN overrides_json TEXT NOT NULL DEFAULT '{}'"))

    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS idempotency_records (
                key VARCHAR(200) PRIMARY KEY,
                method VARCHAR(16) NOT NULL,
                path VARCHAR(500) NOT NULL,
                request_hash VARCHAR(128) NOT NULL,
                status_code INTEGER NOT NULL,
                response_json TEXT NOT NULL,
                created_at DATETIME NOT NULL
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS hook_deliveries (
                id VARCHAR(64) PRIMARY KEY,
                hook_name VARCHAR(128) NOT NULL,
                event_type VARCHAR(128) NOT NULL,
                payload_json TEXT NOT NULL,
                status VARCHAR(32) NOT NULL,
                detail TEXT NOT NULL DEFAULT '',
                delivered_at DATETIME NOT NULL
            )
            """
        )
    )


def _downgrade_0004_m03_service_tables(conn: Connection) -> None:
    conn.execute(text("DROP TABLE IF EXISTS hook_deliveries"))
    conn.execute(text("DROP TABLE IF EXISTS idempotency_records"))
    cols = {row[1] for row in conn.execute(text("PRAGMA table_info(events)")).fetchall()}
    for col in ("overrides_json", "exdates_json", "recurrence_json"):
        if col in cols:
            conn.execute(text(f"ALTER TABLE events DROP COLUMN {col}"))


MIGRATIONS: list[Migration] = [
    Migration(1, "0001_initial_schema", _upgrade_0001_initial, _downgrade_0001_initial),
    Migration(2, "0002_add_retention_and_soft_delete_indexes", _upgrade_0002_indexes, _downgrade_0002_indexes),
    Migration(3, "0003_add_note_summary_with_data_backfill", _upgrade_0003_note_summary_backfill, _downgrade_0003_note_summary_backfill),
    Migration(4, "0004_m03_service_tables", _upgrade_0004_m03_service_tables, _downgrade_0004_m03_service_tables),
]


def _ensure_migrations_table(conn: Connection) -> None:
    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name VARCHAR(200) NOT NULL,
                applied_at DATETIME NOT NULL
            )
            """
        )
    )


def get_current_schema_version(db: DatabaseManager) -> int:
    with db.engine.begin() as conn:
        _ensure_migrations_table(conn)
        row = conn.execute(text("SELECT MAX(version) FROM schema_migrations")).fetchone()
        return int(row[0]) if row and row[0] is not None else 0


def upgrade_to(db: DatabaseManager, target_version: int | None = None) -> int:
    """Apply pending migrations up to `target_version` (or latest if None)."""
    target = MIGRATIONS[-1].version if target_version is None else target_version
    with db.engine.begin() as conn:
        _ensure_migrations_table(conn)
        applied = {
            int(row[0])
            for row in conn.execute(text("SELECT version FROM schema_migrations")).fetchall()
        }
        for migration in MIGRATIONS:
            if migration.version <= target and migration.version not in applied:
                migration.upgrade_fn(conn)
                conn.execute(
                    text(
                        "INSERT INTO schema_migrations (version, name, applied_at) "
                        "VALUES (:v, :name, :ts)"
                    ),
                    {
                        "v": migration.version,
                        "name": migration.name,
                        "ts": datetime.now(UTC).isoformat(),
                    },
                )
        row = conn.execute(text("SELECT MAX(version) FROM schema_migrations")).fetchone()
        return int(row[0]) if row and row[0] is not None else 0


def downgrade_to(db: DatabaseManager, target_version: int) -> int:
    """Roll back applied migrations down to `target_version`."""
    with db.engine.begin() as conn:
        _ensure_migrations_table(conn)
        applied = {
            int(row[0])
            for row in conn.execute(text("SELECT version FROM schema_migrations")).fetchall()
        }
        for migration in reversed(MIGRATIONS):
            if migration.version > target_version and migration.version in applied:
                migration.downgrade_fn(conn)
                conn.execute(
                    text("DELETE FROM schema_migrations WHERE version = :v"),
                    {"v": migration.version},
                )
        row = conn.execute(text("SELECT MAX(version) FROM schema_migrations")).fetchone()
        return int(row[0]) if row and row[0] is not None else 0
