"""Antigravity conversations (`brain/<id>/`). See `gemini_export` for the web app."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from app.adapters import gemini_export
from app.adapters.base import (
    BaseProviderAdapter,
    CanonicalAttachment,
    CanonicalConversation,
    ScanEvent,
    ScanWarning,
)
from app.adapters.exports import ExportFile
from app.adapters.local_files import (
    MessageLog,
    ReadStats,
    as_dict,
    as_list,
    clean_text,
    make_title,
    missing_folders,
    optional_text,
    parse_time,
    query_readonly,
    read_jsonl,
    scan_conversation,
    to_json,
)
from app.security import is_sensitive_path

_TRANSCRIPTS = ("transcript_full.jsonl", "transcript.jsonl")
_SUMMARY_COLUMNS = (
    "conversation_id",
    "title",
    "preview",
    "last_modified_time",
    "workspace_uris",
    "project_id",
    "parent_conversation_id",
)
# What Antigravity stores for conversations that belong to no project.
_NO_PROJECT = "outside-of-project"
_ARTIFACT_TYPES = {
    ".md": "text/markdown",
    ".html": "text/html",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}


class GeminiAdapter(BaseProviderAdapter):
    provider_id = "gemini"

    def scan_incremental(
        self, paths: Sequence[Path], since: datetime | None
    ) -> Iterator[ScanEvent]:
        if warning := missing_folders(paths, ("brain",)):
            yield warning
            return
        for root in paths:
            brain = root / "brain"
            if not brain.is_dir():
                continue
            summaries = {
                str(row["conversation_id"]): row
                for row in query_readonly(
                    root / "conversation_summaries.db", "conversation_summaries", _SUMMARY_COLUMNS
                )
                if row.get("conversation_id")
            }
            try:
                folders = sorted(path for path in brain.iterdir() if path.is_dir())
            except OSError as exc:
                yield ScanWarning(message=f"Cannot list {brain}: {type(exc).__name__}")
                continue
            for folder in folders:
                try:
                    transcript = _transcript(folder)
                    artifacts = _artifacts(folder) if transcript else []
                except OSError as exc:
                    yield ScanWarning(message=f"Cannot list {folder}: {type(exc).__name__}")
                    continue
                if transcript is None:
                    continue
                summary = summaries.get(folder.name, {})
                yield scan_conversation(
                    folder.name,
                    [transcript, *artifacts],
                    since,
                    lambda i=folder.name, t=transcript, a=artifacts, s=summary: _parse(i, t, a, s),
                    known=_known(summary),
                )

    def parse_web_export(self, export: Path) -> Iterator[CanonicalConversation | ScanWarning]:
        with ExportFile(export) as opened:
            yield from gemini_export.parse_activity(opened)


def _project_id(summary: dict[str, Any]) -> str | None:
    project_id = optional_text(summary.get("project_id"))
    return None if project_id == _NO_PROJECT else project_id


def _known(summary: dict[str, Any]) -> dict[str, Any]:
    """What the database alone tells about a conversation."""
    known: dict[str, Any] = {"metadata": {}}
    if "project_id" in summary:
        project_id = _project_id(summary)
        known["category"] = "project" if project_id else "code"
        known["metadata"]["project_id"] = project_id
    if "parent_conversation_id" in summary:
        parent = optional_text(summary["parent_conversation_id"])
        known["metadata"]["side_parent_id"] = parent
    return known


def _transcript(folder: Path) -> Path | None:
    logs = folder / ".system_generated" / "logs"
    for name in _TRANSCRIPTS:
        path = logs / name
        if path.is_file() and not is_sensitive_path(path):
            return path
    return None


def _artifacts(folder: Path) -> list[Path]:
    """Files directly in the conversation folder; working folders are not searched."""
    return sorted(
        path
        for path in folder.iterdir()
        if path.suffix.lower() in _ARTIFACT_TYPES and path.is_file() and not is_sensitive_path(path)
    )


def _parse(
    conversation_id: str, transcript: Path, artifacts: list[Path], summary: dict[str, Any]
) -> CanonicalConversation:
    log = MessageLog()
    stats = ReadStats()
    model: str | None = None
    first_user_text: str | None = None
    first_time: datetime | None = None
    last_time: datetime | None = None

    for index, record in enumerate(read_jsonl(transcript, stats)):
        kind = record.get("type")
        step = f"step-{record.get('step_index', f'line{index}')}"
        at = parse_time(record.get("created_at"))
        if at is not None:
            first_time = min(first_time or at, at)
            last_time = max(last_time or at, at)
        content = to_json(record.get("content"))
        if kind == "USER_INPUT":
            first_user_text = first_user_text or make_title(content)
            log.add(f"{step}-user", "user", content, created_at=at)
        elif kind == "PLANNER_RESPONSE":
            current = optional_text(record.get("model"))
            model = current or model
            log.add(
                f"{step}-thinking",
                "assistant",
                clean_text(record.get("thinking")),
                kind="thinking",
                model=current,
                created_at=at,
            )
            log.add(f"{step}-text", "assistant", content, model=current, created_at=at)
            for number, raw in enumerate(as_list(record.get("tool_calls"))):
                call = as_dict(raw)
                log.add(
                    f"{step}-tool-{number}",
                    "assistant",
                    to_json(call.get("args", call)) or "{}",
                    kind="tool_call",
                    tool_name=call.get("name"),
                    model=current,
                    created_at=at,
                )
        elif kind == "GENERIC":
            log.add(f"{step}-result", "tool", content, kind="tool_result", created_at=at)
        elif kind == "SYSTEM_MESSAGE":
            log.add(f"{step}-sys", "system", content, created_at=at)

    messages = log.values()
    metadata: dict[str, Any] = {"skipped_lines": stats.bad_lines} if stats.bad_lines else {}
    if project_id := _project_id(summary):
        metadata["project_id"] = project_id
    if parent := optional_text(summary.get("parent_conversation_id")):
        metadata["side_parent_id"] = parent
    attachments = [_attachment(path) for path in artifacts]
    target = next(
        (i for i in reversed(range(len(messages))) if messages[i].role == "assistant"), None
    )
    if attachments and target is not None:
        messages[target] = messages[target].model_copy(update={"attachments": attachments})
    elif attachments:
        metadata["artifacts"] = [a.model_dump(mode="json", exclude_none=True) for a in attachments]

    return CanonicalConversation(
        external_id=conversation_id,
        category="project" if project_id else "code",
        title=make_title(summary.get("title"))
        or make_title(summary.get("preview"))
        or first_user_text,
        workspace=_workspace(summary.get("workspace_uris")),
        model=model,
        source_path=clean_text(str(transcript)),
        created_at=first_time,
        updated_at=last_time or parse_time(summary.get("last_modified_time")),
        metadata=metadata,
        messages=messages,
    )


def _attachment(path: Path) -> CanonicalAttachment:
    return CanonicalAttachment(
        external_id=f"artifact:{clean_text(path.name)}",
        filename=clean_text(path.name),
        mime_type=_ARTIFACT_TYPES[path.suffix.lower()],
        size_bytes=path.stat().st_size,
        source_path=clean_text(str(path)),
    )


def _workspace(value: Any) -> str | None:
    """Turn the first workspace URI into a path. The column holds JSON or plain text."""
    text = optional_text(value)
    if text is None:
        return None
    try:
        decoded = json.loads(text)
    except ValueError:
        decoded = re.split(r"[\r\n,]+", text)
    uris = [decoded] if isinstance(decoded, str) else as_list(decoded)
    uri = next((item.strip() for item in uris if isinstance(item, str) and item.strip()), None)
    if uri is None:
        return None
    path = unquote(re.sub(r"^file://", "", uri))
    # file:///c:/work names a drive, file:///home/me an absolute POSIX path.
    path = re.sub(r"^/(?=[A-Za-z]:)", "", path)
    return clean_text(path.rstrip("/") or path) or None
