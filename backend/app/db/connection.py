"""Connections, transactions and schema migrations."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from importlib import resources
from pathlib import Path

_MIGRATION_NAME = re.compile(r"^(\d{4})_\w+\.sql$")


class SchemaError(RuntimeError):
    """The database schema does not match this version of the application."""


def connect(path: Path) -> sqlite3.Connection:
    # Autocommit mode: transactions are always opened explicitly with `transaction()`.
    # FastAPI may run a dependency and its endpoint on different worker threads, but never
    # at the same time, so the same-thread check is switched off.
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")  # safe against corruption in WAL mode
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[None]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def _migrations() -> list[tuple[int, str]]:
    found = []
    for entry in resources.files("app.db").joinpath("migrations").iterdir():
        if match := _MIGRATION_NAME.match(entry.name):
            found.append((int(match[1]), entry.read_text(encoding="utf-8")))
    return sorted(found)


def _statements(script: str) -> Iterator[str]:
    """Split a script into statements, keeping trigger bodies in one piece."""
    buffer = ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            yield buffer
            buffer = ""
    if buffer.strip():
        raise SchemaError(f"Unterminated statement in migration: {buffer.strip()[:80]}")


def schema_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations, each in its own transaction, and return the version."""
    migrations = _migrations()
    latest = migrations[-1][0]
    if schema_version(conn) > latest:
        raise SchemaError(
            f"The vault uses schema {schema_version(conn)}, but this version only knows "
            f"{latest}. Please upgrade the application."
        )
    for version, script in migrations:
        if schema_version(conn) >= version:
            continue
        with transaction(conn):
            # Another process may have migrated while we waited for the lock.
            if schema_version(conn) >= version:
                continue
            for statement in _statements(script):
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {version:d}")
    return schema_version(conn)


def open_database(path: Path) -> sqlite3.Connection:
    """Create the vault directory if needed, connect, and bring the schema up to date."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        migrate(conn)
    except BaseException:
        conn.close()
        raise
    return conn
