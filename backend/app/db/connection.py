"""Connections, transactions and schema migrations."""

from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from importlib import resources
from pathlib import Path

from app.db.cjk import cjk_bigrams
from app.titles import fallback_title, is_envelope, prompt_title
from app.workspaces import is_scratch_folder

logger = logging.getLogger(__name__)

_MIGRATION_NAME = re.compile(r"^(\d{4})_\w+\.sql$")


class SchemaError(RuntimeError):
    """The database schema does not match this version of the application."""


def connect(path: Path) -> sqlite3.Connection:
    # Autocommit mode: transactions are always opened explicitly with `transaction()`.
    # FastAPI may run a dependency and its endpoint on different worker threads, but never
    # at the same time, so the same-thread check is switched off.
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.create_function("cjk_bigrams", 1, cjk_bigrams, deterministic=True)  # used by triggers
    conn.create_function("prompt_title", 1, prompt_title, deterministic=True)  # and migrations
    conn.create_function("fallback_title", 1, fallback_title, deterministic=True)
    conn.create_function("is_envelope", 1, is_envelope, deterministic=True)
    conn.create_function("is_scratch_folder", 1, is_scratch_folder, deterministic=True)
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


def latest_schema_version() -> int:
    return _migrations()[-1][0]


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations, each in its own transaction, and return the version."""
    migrations = _migrations()
    latest = migrations[-1][0]
    if schema_version(conn) > latest:
        raise SchemaError(
            f"The vault uses schema {schema_version(conn)}, but this version only knows "
            f"{latest}. Please upgrade the application."
        )
    is_upgrade = schema_version(conn) > 0
    for version, script in migrations:
        if schema_version(conn) >= version:
            continue
        with transaction(conn):
            # Another process may have migrated while we waited for the lock.
            if schema_version(conn) >= version:
                continue
            if is_upgrade:
                logger.warning("Upgrading the vault to schema %d, please wait", version)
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
