"""Runs adapters against their sources and stores what they find."""

from __future__ import annotations

import logging
import os
import sqlite3
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from app.adapters import AdapterRegistry
from app.adapters.base import (
    BaseProviderAdapter,
    CanonicalConversation,
    ScanWarning,
    UnchangedConversation,
)
from app.config import ConfigStore, SourceConfig
from app.db import repository, transaction
from app.security import is_sensitive_path, redact_text

logger = logging.getLogger(__name__)

_MAX_NOTES = 50


def effective_paths(adapter: BaseProviderAdapter, source: SourceConfig) -> list[Path]:
    """The user's own paths if there are any, otherwise the detected ones that exist.

    Two paths can lead to one directory, for example through a link. It is read only once.
    """
    paths = source.paths or [found.path for found in adapter.detect_default_paths() if found.exists]
    unique: dict[str, Path] = {}
    for path in paths:
        unique.setdefault(os.path.normcase(os.path.realpath(path)), path)
    return list(unique.values())


def without_sensitive_files(conversation: CanonicalConversation) -> CanonicalConversation:
    """Drop references to credential files, whatever the adapter let through."""
    messages = [
        message.model_copy(
            update={
                "attachments": [
                    a
                    for a in message.attachments
                    if not is_sensitive_path(a.filename)
                    and not (a.source_path and is_sensitive_path(a.source_path))
                ]
            }
        )
        for message in conversation.messages
    ]
    return conversation.model_copy(update={"messages": messages})


def sync_providers(
    conn: sqlite3.Connection,
    registry: AdapterRegistry,
    store: ConfigStore,
    providers: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """Sync the given providers, or all of them, and return one sync run for each."""
    names = registry.ids() if providers is None else list(dict.fromkeys(providers))
    return [_sync_one(conn, registry.get(name), store.source(name)) for name in names]


def _sync_one(
    conn: sqlite3.Connection, adapter: BaseProviderAdapter, source: SourceConfig
) -> dict[str, Any]:
    provider = adapter.provider_id
    since = repository.last_successful_sync(conn, provider)
    run_id = repository.start_sync_run(conn, provider)
    counts = repository.SyncCounts()
    status = "failed"
    try:
        status = _scan(conn, adapter, source, since, counts)
    except Exception as exc:
        # Conversations stored before the failure stay; nothing gets flagged as missing.
        logger.exception("Sync of %s failed", provider)
        counts.notes.append(redact_text(f"{type(exc).__name__}: {exc}"))
    finally:
        run = repository.finish_sync_run(conn, run_id, status, counts)
    return run


def _scan(
    conn: sqlite3.Connection,
    adapter: BaseProviderAdapter,
    source: SourceConfig,
    since: datetime | None,
    counts: repository.SyncCounts,
) -> str:
    if not source.enabled:
        counts.notes.append("Source is disabled in the settings")
        return "skipped"
    configured = effective_paths(adapter, source)
    paths = [path for path in configured if path.is_dir()]
    if not paths:
        counts.notes.append("No source directory found")
        return "skipped"
    # An unplugged drive must not make its conversations look deleted.
    complete = len(paths) == len(configured)
    if not complete:
        counts.notes.append("Some configured source directories are not available")

    outcomes: dict[str, str] = {}
    try:
        unknown = _consume(conn, adapter, paths, since, outcomes, counts)
        if unknown:
            # "Unchanged" conversations that were never archived, e.g. in a newly added path.
            unknown = _consume(conn, adapter, paths, None, outcomes, counts)
    finally:
        # Also when the scan breaks off: what was stored up to then should be reported.
        tally = Counter(outcomes.values())
        counts.seen = len(outcomes)
        counts.created = tally["created"]
        counts.updated = tally["updated"]
        counts.unchanged = tally["unchanged"]
    if unknown:
        counts.notes.append(f"{len(unknown)} conversations could not be read in full")
    if counts.notes:
        counts.warnings = max(counts.warnings, len(counts.notes))
        return "partial"
    with transaction(conn):
        counts.marked_missing = repository.mark_missing_sources(conn, adapter.provider_id, outcomes)
    return "success"


def _consume(
    conn: sqlite3.Connection,
    adapter: BaseProviderAdapter,
    paths: Sequence[Path],
    since: datetime | None,
    outcomes: dict[str, str],
    counts: repository.SyncCounts,
) -> set[str]:
    """Store one scan. Returns ids reported as unchanged that the vault does not have."""
    provider = adapter.provider_id
    known = repository.known_external_ids(conn, provider)
    unknown: set[str] = set()
    present: list[UnchangedConversation] = []
    warnings: set[str] = set()
    for event in adapter.scan_incremental(paths, since):
        if isinstance(event, ScanWarning):
            note = redact_text(event.message)
            warnings.add(note)
            if note not in counts.notes and len(counts.notes) < _MAX_NOTES:
                counts.notes.append(note)
            continue
        if isinstance(event, UnchangedConversation):
            if event.external_id in known:
                present.append(event)
                outcomes.setdefault(event.external_id, "unchanged")
            else:
                unknown.add(event.external_id)
            continue
        if event.source_path and is_sensitive_path(event.source_path):
            continue
        with transaction(conn):
            outcome = repository.upsert_conversation(
                conn, without_sensitive_files(event), provider=provider
            )
        if outcomes.get(event.external_id, "unchanged") == "unchanged":
            outcomes[event.external_id] = outcome
    with transaction(conn):
        for event in present:
            repository.confirm_present(conn, provider, event.external_id)
            if event.title and repository.rename(conn, provider, event.external_id, event.title):
                outcomes[event.external_id] = "updated"
    counts.warnings = max(counts.warnings, len(warnings))
    return unknown
