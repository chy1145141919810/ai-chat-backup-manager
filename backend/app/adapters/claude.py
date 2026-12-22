"""Claude Code sessions and claude.ai exports. Skeleton: parsing arrives after M0."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from datetime import datetime
from pathlib import Path

from app.adapters.base import (
    AdapterNotReadyError,
    BaseProviderAdapter,
    CanonicalConversation,
    ScanEvent,
)


class ClaudeAdapter(BaseProviderAdapter):
    provider_id = "claude"

    def scan_incremental(
        self, paths: Sequence[Path], since: datetime | None
    ) -> Iterator[ScanEvent]:
        raise AdapterNotReadyError("Reading local Claude history is not implemented yet")

    def parse_web_export(self, export: Path) -> Iterator[CanonicalConversation]:
        raise AdapterNotReadyError("Importing Claude exports is not implemented yet")
