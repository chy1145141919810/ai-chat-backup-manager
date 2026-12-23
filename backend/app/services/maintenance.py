"""Health check and live backup of the vault. Neither ever writes to the vault itself."""

from __future__ import annotations

import os
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from app.db import latest_schema_version, schema_version
from app.db.cjk import cjk_bigrams

_MAX_PROBLEMS = 20


class MaintenanceError(RuntimeError):
    """The operation cannot be carried out. The text is meant for the user."""


@dataclass
class VaultHealth:
    path: Path
    size_bytes: int
    schema: int = 0
    conversations: int = 0
    messages: int = 0
    indexed_messages: int = 0
    problems: list[str] = field(default_factory=list)

    @property
    def healthy(self) -> bool:
        return not self.problems


@contextmanager
def _open_read_only(path: Path) -> Iterator[sqlite3.Connection]:
    if not path.is_file():
        raise MaintenanceError(f"No vault found at {path}")
    location = quote(path.resolve().as_posix())
    # Drive letters and network shares both need the empty host in front.
    uri = "file://" + (location if location.startswith("/") else f"/{location}") + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, isolation_level=None, timeout=10)) as conn:
        # The check of the full-text tables may need it, see app/db/cjk.py.
        conn.create_function("cjk_bigrams", 1, cjk_bigrams, deterministic=True)
        yield conn


def verify_vault(path: Path) -> VaultHealth:
    """Check the file structure and whether every message is in the search index."""
    with _open_read_only(path) as conn:
        health = VaultHealth(path=path, size_bytes=path.stat().st_size)
        try:
            _check(conn, health)
        except sqlite3.DatabaseError as exc:
            health.problems.append(f"The database cannot be read: {exc}")
    return health


def _check(conn: sqlite3.Connection, health: VaultHealth) -> None:
    health.schema = schema_version(conn)
    latest = latest_schema_version()
    if health.schema > latest:
        health.problems.append(
            f"Schema {health.schema} is newer than this version of the application knows"
        )
    elif health.schema < latest:
        health.problems.append(
            f"Schema {health.schema} is out of date, run `ai-chat-backup init` to upgrade it"
        )
    rows = conn.execute(f"PRAGMA quick_check({_MAX_PROBLEMS:d})").fetchall()
    health.problems += [f"quick_check: {row[0]}" for row in rows if row[0] != "ok"]

    # One snapshot for all counts, since a sync may be writing at the same time.
    conn.execute("BEGIN")
    try:
        health.conversations = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
        health.messages = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        # Counting messages_fts itself would only count `messages` again, because the
        # index takes its rows from there. The docsize table has one row per indexed message.
        health.indexed_messages = conn.execute(
            "SELECT COUNT(*) FROM messages_fts_docsize"
        ).fetchone()[0]
        unindexed = conn.execute(
            "SELECT COUNT(*) FROM messages m "
            "WHERE NOT EXISTS (SELECT 1 FROM messages_fts_docsize d WHERE d.id = m.id)"
        ).fetchone()[0]
    finally:
        conn.execute("ROLLBACK")
    if unindexed or health.messages != health.indexed_messages:
        health.problems.append(
            f"The search index does not match: {health.messages} messages, "
            f"{health.indexed_messages} indexed, {unindexed} missing from the index"
        )


def snapshot_vault(source: Path, destination: Path, *, now: datetime | None = None) -> Path:
    """Copy the vault into one consistent file while it may be in use, and return its path.

    Copying `vault.db` by hand can miss changes that are still in `vault.db-wal`. A folder as
    the destination gets a file with the current time in its name.
    """
    if destination.is_dir():
        stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
        destination = destination / f"vault-{stamp}.db"
    if destination.exists():
        raise MaintenanceError(f"{destination} already exists and will not be overwritten")
    if not destination.parent.is_dir():
        # Creating it could fill the mount point of a drive that is not connected.
        raise MaintenanceError(f"The folder {destination.parent} does not exist")
    with _open_read_only(source) as conn:
        handle, name = tempfile.mkstemp(
            dir=destination.parent, prefix=".snapshot-", suffix=".partial"
        )
        os.close(handle)
        partial = Path(name)
        try:
            with closing(sqlite3.connect(partial, isolation_level=None)) as target:
                # All pages in one step: otherwise every write to the vault restarts the copy.
                conn.backup(target, pages=-1)
                # The copy must work as a single file, also on read-only media.
                target.execute("PRAGMA journal_mode = DELETE")
                result = target.execute("PRAGMA quick_check(1)").fetchone()[0]
            if result != "ok":
                raise MaintenanceError(f"The copy is damaged and was discarded: {result}")
            if destination.exists():
                raise MaintenanceError(f"{destination} already exists and will not be overwritten")
            partial.replace(destination)
        except (sqlite3.Error, OSError) as exc:
            raise MaintenanceError(f"The backup failed: {exc}") from exc
        finally:
            partial.unlink(missing_ok=True)
    return destination
