"""Shared building blocks for adapters that read an application's local files.

Everything here is strictly read-only, and nothing puts message text into a warning.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import zstandard

from app.adapters.base import (
    CanonicalAttachment,
    CanonicalConversation,
    CanonicalMessage,
    MessageKind,
    Role,
    ScanEvent,
    ScanWarning,
    UnchangedConversation,
)
from app.security import is_sensitive_path
from app.titles import shorten

logger = logging.getLogger(__name__)

_CHUNK = 1 << 18


# --- Files ----------------------------------------------------------------------------


def walk_files(root: Path, suffixes: tuple[str, ...]) -> Iterator[Path | ScanWarning]:
    """Yield matching files below ``root``, leaving out credential files.

    An unreadable directory becomes a warning: skipping it silently would make its
    conversations look deleted.
    """
    if not root.is_dir():
        return
    errors: list[OSError] = []
    for folder, _, names in os.walk(root, onerror=errors.append):
        for name in sorted(names):
            path = Path(folder, name)
            if name.endswith(suffixes) and not is_sensitive_path(path):
                yield path
    for error in errors:
        yield ScanWarning(message=f"Cannot list {error.filename}: {type(error).__name__}")


def missing_folders(paths: Sequence[Path], folders: Sequence[str]) -> ScanWarning | None:
    """Warn when no path contains any of the folders an application keeps its history in.

    That points to a wrong path rather than to a history that was deleted.
    """
    if any((root / folder).is_dir() for root in paths for folder in folders):
        return None
    return ScanWarning(message=f"No {' or '.join(folders)} folder in the source directory")


def _zstd_chunks(raw: Iterable[bytes]) -> Iterator[bytes]:
    decompressor = zstandard.ZstdDecompressor()
    frame = decompressor.decompressobj()
    started = False
    for chunk in raw:
        while chunk:
            started = True
            if data := frame.decompress(chunk):
                yield data
            chunk = b""
            if frame.eof:
                chunk = frame.unused_data
                frame = decompressor.decompressobj()
                started = False
    if started:
        raise EOFError("compressed file is cut off")


def _lines(chunks: Iterable[bytes]) -> Iterator[tuple[bytes, bool]]:
    """Split into lines; the flag tells whether the line was terminated."""
    pending: list[bytes] = []
    for chunk in chunks:
        first, *rest = chunk.split(b"\n")
        pending.append(first)
        for part in rest:
            yield b"".join(pending), True
            pending = [part]
    if tail := b"".join(pending):
        yield tail, False


@dataclass
class ReadStats:
    bad_lines: int = 0


def read_jsonl(path: Path, stats: ReadStats | None = None) -> Iterator[dict[str, Any]]:
    """Stream the objects of a ``.jsonl`` or ``.jsonl.zst`` file.

    Broken lines are counted and skipped. An unterminated last line that does not parse is
    simply still being written.
    """
    if is_sensitive_path(path):
        raise PermissionError("credential files are never opened")
    with path.open("rb") as handle:
        chunks: Iterable[bytes] = iter(lambda: handle.read(_CHUNK), b"")
        if path.suffix == ".zst":
            chunks = _zstd_chunks(chunks)
        for line, terminated in _lines(chunks):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except (ValueError, RecursionError):
                record = None
            if isinstance(record, dict):
                yield record
            elif terminated and stats is not None:
                stats.bad_lines += 1


def query_readonly(path: Path, table: str, columns: Sequence[str]) -> list[dict[str, Any]]:
    """Read those of ``columns`` that exist. Returns nothing if the database is unusable.

    ``mode=ro`` alone still creates ``-wal`` and ``-shm`` files next to a WAL database that
    nobody has open. ``immutable=1`` prevents that; it is only left out while the owning
    application is running, because recent changes are then in the WAL.
    """
    if is_sensitive_path(path) or not path.is_file():
        return []
    in_use = all(path.with_name(path.name + suffix).exists() for suffix in ("-wal", "-shm"))
    uri = path.absolute().as_uri() + ("?mode=ro" if in_use else "?mode=ro&immutable=1")
    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as conn:
            present = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
            names = [column for column in columns if column in present]
            if not names:
                return []
            selected = ", ".join(f'"{name}"' for name in names)
            rows = conn.execute(f'SELECT {selected} FROM "{table}"').fetchall()  # noqa: S608
    except sqlite3.Error as exc:
        logger.info("Ignoring optional metadata in %s: %s", path.name, type(exc).__name__)
        return []
    return [dict(zip(names, row, strict=True)) for row in rows]


# --- Values ---------------------------------------------------------------------------


def as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def clean_text(value: Any) -> str:
    """Return storable text: no lone surrogates and no NUL characters. "" if not a string."""
    if not isinstance(value, str):
        return ""
    return value.encode("utf-8", "replace").decode("utf-8").replace("\x00", "\ufffd")


def optional_text(value: Any) -> str | None:
    return clean_text(value).strip() or None


def make_title(value: Any) -> str | None:
    return shorten(clean_text(value))


def to_json(value: Any) -> str:
    """Text as it is; anything else as JSON."""
    if isinstance(value, str):
        return clean_text(value)
    return "" if value is None else clean_text(json.dumps(value, ensure_ascii=False))


def parse_time(value: Any) -> datetime | None:
    """Accept ISO 8601 text and Unix seconds; anything else is None."""
    try:
        if isinstance(value, str):
            parsed = datetime.fromisoformat(value)
            return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
        if isinstance(value, int | float) and not isinstance(value, bool):
            return datetime.fromtimestamp(value, UTC)
    except (ValueError, OverflowError, OSError):
        pass
    return None


def blocks_text(content: Any) -> str:
    """Flatten message content. Embedded files become a placeholder, not base64 text."""
    if isinstance(content, str):
        return clean_text(content)
    if isinstance(content, dict):
        content = [content]
    parts = []
    for block in as_list(content):
        if isinstance(block, str):
            parts.append(clean_text(block))
            continue
        block = as_dict(block)
        kind = str(block.get("type", ""))
        if isinstance(block.get("text"), str):
            parts.append(clean_text(block["text"]))
        elif "image" in kind:
            parts.append("[image]")
        elif kind in {"document", "file", "input_file"}:
            parts.append("[file]")
    return "\n".join(part for part in parts if part)


# --- Messages and scanning ------------------------------------------------------------


@dataclass
class MessageLog:
    """Collects messages and guarantees unique ids."""

    messages: dict[str, CanonicalMessage] = field(default_factory=dict)

    def add(
        self,
        external_id: str,
        role: Role,
        content: str,
        *,
        kind: MessageKind = "text",
        tool_name: Any = None,
        model: Any = None,
        created_at: datetime | None = None,
        metadata: dict[str, Any] | None = None,
        attachments: list[CanonicalAttachment] | None = None,
    ) -> None:
        """Add a message, unless it has neither content nor attachments.

        Applications repeat entries while streaming. For an id that is already present the
        longer version wins if one continues the other; different content gets a suffix.
        """
        if not content.strip():
            if not attachments:
                return
            content = "[file]"
        external_id = clean_text(external_id)
        base, number = external_id, 1
        while (known := self.messages.get(external_id)) is not None:
            if (known.role, known.kind) == (role, kind):
                if known.content.startswith(content):
                    return
                if content.startswith(known.content):
                    self.messages[external_id] = known.model_copy(update={"content": content})
                    return
            number += 1
            external_id = f"{base}#{number}"
        self.messages[external_id] = CanonicalMessage(
            external_id=external_id,
            role=role,
            kind=kind,
            content=content,
            tool_name=optional_text(tool_name),
            model=optional_text(model),
            created_at=created_at,
            metadata=metadata or {},
            attachments=attachments or [],
        )

    def values(self) -> list[CanonicalMessage]:
        return list(self.messages.values())


def scan_conversation(
    external_id: str,
    files: Sequence[Path],
    since: datetime | None,
    parse: Callable[[], CanonicalConversation],
    known: dict[str, Any] | None = None,
) -> ScanEvent:
    """Parse one conversation, or skip it when none of its files changed since ``since``.

    ``known`` holds further fields of ``UnchangedConversation`` in case it is skipped.
    A failure is confined to this conversation and reported as a warning.
    """
    try:
        if since is not None:
            newest = max(file.stat().st_mtime for file in files)
            if datetime.fromtimestamp(newest, UTC) <= since:
                return UnchangedConversation(external_id=external_id, **(known or {}))
        return parse()
    except Exception as exc:
        # The exception text may quote the conversation, so only its type is reported.
        return ScanWarning(message=f"Cannot read {files[0].name}: {type(exc).__name__}")
