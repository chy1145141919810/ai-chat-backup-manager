"""The part that ChatGPT and Claude exports have in common."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

from app.adapters.base import CanonicalConversation, ScanWarning
from app.adapters.exports import ExportError, ExportFile
from app.adapters.local_files import as_dict


def parse_conversations(
    export: Path, parse: Callable[[dict[str, Any]], CanonicalConversation]
) -> Iterator[CanonicalConversation | ScanWarning]:
    """Read every `conversations.json` of an export; one broken entry does not stop it."""
    with ExportFile(export) as opened:
        files = opened.conversation_files()
        if not files:
            raise ExportError("导出包里没有找到 conversations.json")
        for name in files:
            yield from parse_records(opened.records(name), parse)


def parse_records(
    records: Iterable[Any], parse: Callable[[dict[str, Any]], CanonicalConversation]
) -> Iterator[CanonicalConversation | ScanWarning]:
    for number, record in enumerate(records, start=1):
        try:
            yield parse(as_dict(record))
        except (ValueError, TypeError, AttributeError) as exc:
            # The exception text may quote the conversation.
            yield ScanWarning(message=f"第 {number} 条对话无法读取，已跳过（{type(exc).__name__}）")
