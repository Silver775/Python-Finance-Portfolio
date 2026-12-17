"""SQLite connection, schema and transaction helpers."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from finledger.errors import FatalError

SCHEMA_VERSION = 1

_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS accounts (
        code TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        account_type TEXT NOT NULL
            CHECK (account_type IN ('ASSET', 'LIABILITY', 'EQUITY', 'INCOME', 'EXPENSE')),
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS entries (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        entry_date TEXT NOT NULL,
        description TEXT NOT NULL,
        source TEXT NOT NULL,
        external_id TEXT,
        created_at TEXT NOT NULL,
        UNIQUE (source, external_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS postings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        entry_id INTEGER NOT NULL REFERENCES entries (id) ON DELETE CASCADE,
        account_code TEXT NOT NULL REFERENCES accounts (code),
        direction TEXT NOT NULL CHECK (direction IN ('DEBIT', 'CREDIT')),
        amount_minor INTEGER NOT NULL CHECK (amount_minor > 0)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_postings_account ON postings (account_code, entry_id)",
    "CREATE INDEX IF NOT EXISTS idx_postings_entry ON postings (entry_id)",
)


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Open a SQLite connection with foreign keys enabled."""
    raw = str(db_path)
    if raw != ":memory:":
        path = Path(raw)
        if path.parent != Path(""):
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise FatalError(f"cannot create database directory: {exc}") from exc
    try:
        conn = sqlite3.connect(raw)
    except sqlite3.Error as exc:
        raise FatalError(f"cannot open database: {exc}") from exc
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
    except sqlite3.Error as exc:
        conn.close()
        raise FatalError(f"cannot configure database: {exc}") from exc
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Create the schema when missing and validate the schema version."""
    try:
        current = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if current not in (0, SCHEMA_VERSION):
            raise FatalError(
                f"unsupported database schema version {current}; expected {SCHEMA_VERSION}"
            )
        if current == 0:
            conn.execute("BEGIN IMMEDIATE")
            for statement in _SCHEMA_STATEMENTS:
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.execute("COMMIT")
    except sqlite3.Error as exc:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise FatalError(f"cannot initialize database schema: {exc}") from exc


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run a block inside an immediate SQLite transaction."""
    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.Error as exc:
        raise FatalError(f"cannot start transaction: {exc}") from exc
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    else:
        try:
            conn.execute("COMMIT")
        except sqlite3.Error as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise FatalError(f"cannot commit transaction: {exc}") from exc
