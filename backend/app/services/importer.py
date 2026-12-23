"""Imports the official data exports of ChatGPT, Claude and Gemini."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from app.adapters import AdapterRegistry
from app.adapters.base import CanonicalConversation, ScanWarning
from app.adapters.claude_cloud_export import cloud_files
from app.adapters.exports import ExportError, ExportFile
from app.adapters.gemini_export import activity_files
from app.db import repository, transaction
from app.services.sync import without_sensitive_files

logger = logging.getLogger(__name__)

AUTO = "auto"
WEB_PROVIDERS = ("chatgpt", "claude", "gemini")
MAX_UPLOAD_BYTES = 512 * 1024 * 1024
_MAX_NOTES = 50
_MAX_MANIFEST_BYTES = 4 * 1024 * 1024
_MARKERS = {"mapping": "chatgpt", "chat_messages": "claude"}


def detect_provider(path: Path) -> str | None:
    """Tell from the content which service an export comes from."""
    with ExportFile(path) as export:
        for name in export.conversation_files():
            if not export.starts_with(name, "["):
                continue
            for index, record in enumerate(export.records(name)):
                if isinstance(record, dict):
                    for marker, provider in _MARKERS.items():
                        if marker in record:
                            return provider
                if index >= 20:
                    break
        if cloud_files(export):
            return "claude"
        return "gemini" if activity_files(export) else None


def _is_claude_manifest(path: Path) -> bool:
    """Claude first offers a list of download links, `manifest-*.json`, then the archives."""
    with ExportFile(path) as export:
        if export.is_zip or not export.starts_with(path.name, "{"):
            return False
        with export.open(path.name) as handle:
            data = handle.read(_MAX_MANIFEST_BYTES + 1)
    if len(data) > _MAX_MANIFEST_BYTES:
        return False
    try:
        files = json.loads(data.decode("utf-8-sig")).get("data_files")
    except (ValueError, RecursionError):
        return False
    return isinstance(files, list) and any(
        isinstance(item, dict) and "export_url" in item for item in files
    )


def import_web_export(
    conn: sqlite3.Connection, registry: AdapterRegistry, path: Path, provider: str = AUTO
) -> dict[str, Any]:
    """Store every conversation of an export and return the counts.

    Raises `ExportError` when nothing could be imported. The result is deliberately not
    recorded as a sync run: the next local sync uses the last successful run to decide
    which files changed, and would then skip changes made before the import.
    """
    if provider in (AUTO, "claude") and _is_claude_manifest(path):
        raise ExportError(
            "这是 Claude 的导出清单，里面只有下载链接，没有对话。请先打开清单中的链接，下载 "
            "conversations-*.zip（常规聊天）或 claude_code_cloud-*.zip（项目协调者与讨论串），"
            "再分别导入这些压缩包"
        )
    if provider == AUTO:
        detected = detect_provider(path)
        if detected is None:
            raise ExportError(
                "无法识别这个文件。请选择 ChatGPT、Claude 或 Google Takeout 的官方导出包"
                "（.zip），或其中的 conversations.json、MyActivity.json、MyActivity.html"
            )
        provider = detected
    elif provider not in WEB_PROVIDERS:
        raise ExportError(f"不支持的平台：{provider}")

    outcomes: dict[str, str] = {}
    warnings: list[str] = []
    try:
        _store(conn, provider, registry.get(provider).parse_web_export(path), outcomes, warnings)
    except ExportError as exc:
        if not outcomes:
            raise
        # What came before the damaged part is kept; importing again adds the rest.
        warnings.append(f"导入中断，只保存了前面的对话：{exc}")
    if provider == "gemini" and outcomes:
        with transaction(conn):
            repository.supersede_gemini_exchanges(conn)
    if not outcomes:
        raise ExportError(warnings[0] if warnings else "导出包里没有找到对话")
    tally = Counter(outcomes.values())
    notes = warnings[:_MAX_NOTES]
    if len(warnings) > _MAX_NOTES:
        notes.append(f"另有 {len(warnings) - _MAX_NOTES} 条告警未列出")
    return {
        "provider": provider,
        "seen": len(outcomes),
        "created": tally["created"],
        "updated": tally["updated"],
        "unchanged": tally["unchanged"],
        "warnings": len(warnings),
        "detail": "\n".join(notes) or None,
    }


def _store(
    conn: sqlite3.Connection,
    provider: str,
    events: Iterable[CanonicalConversation | ScanWarning],
    outcomes: dict[str, str],
    warnings: list[str],
) -> None:
    for event in events:
        if isinstance(event, ScanWarning):
            warnings.append(event.message)
            continue
        with transaction(conn):
            outcome = repository.upsert_conversation(
                conn, without_sensitive_files(event), provider=provider
            )
        if outcomes.get(event.external_id, "unchanged") == "unchanged":
            outcomes[event.external_id] = outcome
