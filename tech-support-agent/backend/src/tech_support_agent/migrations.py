from __future__ import annotations

from sqlalchemy import Engine, text


_TRACE_COLUMNS = {
    "model_profile": "VARCHAR(96) NOT NULL DEFAULT ''",
    "model_calls": "JSON NOT NULL DEFAULT '[]'",
    "context_events": "JSON NOT NULL DEFAULT '[]'",
}

_SESSION_ARCHIVE_COLUMNS = {
    "context_summary": "TEXT NOT NULL DEFAULT ''",
    "context_summary_covered_seq_no": "INTEGER NOT NULL DEFAULT 0",
    "context_summary_covered_request_id": "VARCHAR(64)",
    "context_summary_version": "INTEGER NOT NULL DEFAULT 0",
    "context_summary_updated_at": "DATETIME",
}


def upgrade_schema(engine: Engine) -> None:
    """Apply additive SQLite upgrades before repositories access new trace fields."""
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE IF NOT EXISTS schema_migrations "
                "(version INTEGER PRIMARY KEY, applied_at DATETIME DEFAULT CURRENT_TIMESTAMP)"
            )
        )
        trace_columns = {
            row[1]
            for row in connection.execute(text("PRAGMA table_info(trace_logs)")).fetchall()
        }
        for name, definition in _TRACE_COLUMNS.items():
            if name not in trace_columns:
                connection.execute(text(f"ALTER TABLE trace_logs ADD COLUMN {name} {definition}"))

        # `Base.metadata.create_all()` creates this table for new databases. On
        # an existing SQLite database, add the private rolling-memory fields
        # without touching the persisted transcript or trace tables.
        archive_columns = {
            row[1]
            for row in connection.execute(
                text("PRAGMA table_info(session_archives)")
            ).fetchall()
        }
        if archive_columns:
            for name, definition in _SESSION_ARCHIVE_COLUMNS.items():
                if name not in archive_columns:
                    connection.execute(
                        text(f"ALTER TABLE session_archives ADD COLUMN {name} {definition}")
                    )
        connection.execute(
            text("INSERT OR IGNORE INTO schema_migrations(version) VALUES (2)")
        )
        connection.execute(
            text("INSERT OR IGNORE INTO schema_migrations(version) VALUES (3)")
        )
