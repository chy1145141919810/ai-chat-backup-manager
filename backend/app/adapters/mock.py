"""An adapter for tests and front-end development.

It reads ``*.json`` files that already hold a ``CanonicalConversation``.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from app.adapters.base import (
    BaseProviderAdapter,
    CanonicalConversation,
    ScanEvent,
    ScanWarning,
    UnchangedConversation,
)
from app.security import is_sensitive_path


class MockAdapter(BaseProviderAdapter):
    provider_id = "mock"

    def scan_incremental(
        self, paths: Sequence[Path], since: datetime | None
    ) -> Iterator[ScanEvent]:
        for root in paths:
            for file in sorted(root.rglob("*.json")):
                if is_sensitive_path(file.relative_to(root)):
                    continue
                try:
                    conversation = self._read(file)
                    modified = datetime.fromtimestamp(file.stat().st_mtime, UTC)
                except (OSError, ValidationError) as exc:
                    yield ScanWarning(message=f"{file.name}: {type(exc).__name__}")
                    continue
                if since is not None and modified < since:
                    yield UnchangedConversation(external_id=conversation.external_id)
                else:
                    yield conversation

    def parse_web_export(self, export: Path) -> Iterator[CanonicalConversation]:
        yield self._read(export).model_copy(update={"origin": "web_export"})

    @staticmethod
    def _read(file: Path) -> CanonicalConversation:
        return CanonicalConversation.model_validate_json(file.read_bytes())
