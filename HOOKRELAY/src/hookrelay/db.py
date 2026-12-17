"""SQLite connection, schema and transaction helpers for HookRelay."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

from hookrelay.errors import StorageError

SCHEMA_VERSION = 1

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS endpoints (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    description TEXT NOT NULL,
    event_types TEXT,
    secret TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    data_json TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    idempotency_key TEXT UNIQUE,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS deliveries (
    id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    endpoint_id TEXT NOT NULL REFERENCES endpoints(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN ('PENDING', 'DELIVERED', 'DEAD')),
    attempt_count INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL,
    next_attempt_at REAL,
    last_status_code INTEGER,
    last_error TEXT,
    last_duration_ms INTEGER,
    replays INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    delivered_at REAL,
    UNIQUE (event_id, endpoint_id)
);

CREATE INDEX IF NOT EXISTS idx_deliveries_due
    ON deliveries (status, next_attempt_at);
CREATE INDEX IF NOT EXISTS idx_deliveries_event
    ON deliveries (event_id);

CREATE TABLE IF NOT EXISTS delivery_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    delivery_id TEXT NOT NULL REFERENCES deliveries(id) ON DELETE CASCADE,
    attempt_number INTEGER NOT NULL,
    attempted_at REAL NOT NULL,
    duration_ms INTEGER NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('DELIVERED', 'RETRY', 'DEAD')),
    status_code INTEGER,
    response_body TEXT,
    error TEXT,
    next_attempt_at REAL
);

CREATE INDEX IF NOT EXISTS idx_attempts_delivery
    ON delivery_attempts (delivery_id, id);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    """Open a connection configured for safe concurrent local access."""
    try:
        conn = sqlite3.connect(str(path), timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        if str(path) != ":memory:":
            conn.execute("PRAGMA journal_mode = WAL")
    except sqlite3.Error as exc:
        raise StorageError("DATABASE_OPEN_FAILED", f"cannot open database {path}: {exc}") from exc
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Create the schema when empty and reject unknown future versions."""
    try:
        row = conn.execute("PRAGMA user_version").fetchone()
        version = int(row[0]) if row is not None else 0
        if version == 0:
            conn.executescript(SCHEMA_SQL)
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        elif version != SCHEMA_VERSION:
            raise StorageError(
                "SCHEMA_VERSION_UNSUPPORTED",
                f"database schema version {version} is not supported (expected {SCHEMA_VERSION})",
            )
    except sqlite3.Error as exc:
        raise StorageError("SCHEMA_INIT_FAILED", f"cannot initialize schema: {exc}") from exc


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run a block inside ``BEGIN IMMEDIATE`` ... ``COMMIT`` with rollback on error."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        with suppress(sqlite3.Error):
            conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")
