"""Claude Code sessions (`projects/**/*.jsonl`). See `claude_export` for Claude.ai."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from app.adapters import claude_export
from app.adapters.base import (
    BaseProviderAdapter,
    CanonicalConversation,
    ScanEvent,
    ScanWarning,
)
from app.adapters.claude_cloud_export import cloud_files, parse_cloud_export
from app.adapters.conversations_json import parse_conversations
from app.adapters.exports import ExportFile
from app.adapters.local_files import (
    MessageLog,
    ReadStats,
    as_dict,
    blocks_text,
    clean_text,
    make_title,
    missing_folders,
    optional_text,
    parse_time,
    read_jsonl,
    scan_conversation,
    to_json,
    walk_files,
)
from app.security import is_sensitive_path
from app.titles import fallback_title, is_envelope, prompt_title
from app.workspaces import is_scratch_folder

_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)
_MAX_TITLE_BYTES = 64 * 1024


class ClaudeAdapter(BaseProviderAdapter):
    provider_id = "claude"

    def scan_incremental(
        self, paths: Sequence[Path], since: datetime | None
    ) -> Iterator[ScanEvent]:
        if warning := missing_folders(paths, ("projects",)):
            yield warning
            return
        for root in paths:
            projects = root / "projects"
            for file in walk_files(projects, (".jsonl",)):
                if isinstance(file, ScanWarning):
                    yield file
                    continue
                project = file.relative_to(projects).parts[0]
                if (external_id := _path_id(file)) is None:
                    # Without an id in the path only the content can tell which session it is.
                    yield scan_conversation(
                        file.stem, [file], None, lambda f=file, p=project: _parse(f, p, None)
                    )
                    continue
                title_file = _title_file(file)
                yield scan_conversation(
                    external_id,
                    [file, title_file] if title_file else [file],
                    since,
                    lambda f=file, p=project, i=external_id: _parse(f, p, i),
                    known={"title": _read_title(title_file)},
                )

    def parse_web_export(self, export: Path) -> Iterator[CanonicalConversation | ScanWarning]:
        with ExportFile(export) as opened:
            is_cloud = cloud_files(opened) is not None
            has_chats = bool(opened.conversation_files())
        if is_cloud:
            yield from parse_cloud_export(export)
        if has_chats or not is_cloud:
            yield from parse_conversations(export, claude_export.parse_conversation)


def _path_id(file: Path) -> str | None:
    """The conversation id, as far as the path alone determines it.

    A session file is named after its session. Subagents log below
    `<session>/subagents/` with the *parent's* sessionId in every line, so they need an id
    of their own to stay apart from the parent conversation.
    """
    if _UUID.fullmatch(file.stem):
        return file.stem
    parts = file.parts
    if "subagents" in parts:
        parent = parts[len(parts) - 1 - parts[::-1].index("subagents") - 1]
        if _UUID.fullmatch(parent):
            return f"{parent}:{file.stem}"
    return None


def _title_file(session: Path) -> Path | None:
    """Where the app keeps the title that the user gave a session."""
    file = session.with_suffix("") / "custom-title.json"
    return file if not is_sensitive_path(file) and file.is_file() else None


def _read_title(file: Path | None) -> str | None:
    if file is None:
        return None
    try:
        with file.open("rb") as handle:
            data = json.loads(handle.read(_MAX_TITLE_BYTES))
    except (OSError, ValueError, RecursionError):
        return None  # being written, or damaged; the session itself is still fine
    return make_title(as_dict(data).get("customTitle"))


def _parse(file: Path, project: str, external_id: str | None) -> CanonicalConversation:
    log = MessageLog()
    stats = ReadStats()
    seen: set[tuple[str, str, str]] = set()
    tool_names: dict[str, Any] = {}
    session: str | None = None
    workspace: str | None = None
    branch: str | None = None
    title: str | None = None
    spare_title: str | None = None
    custom_title: str | None = None
    in_project = False
    model: str | None = None
    first_time: datetime | None = None
    last_time: datetime | None = None

    for index, record in enumerate(read_jsonl(file, stats)):
        kind = record.get("type")
        if kind == "custom-title":
            custom_title = make_title(record.get("customTitle")) or custom_title
        if kind not in ("user", "assistant") or record.get("isMeta") is True:
            continue
        session = session or optional_text(record.get("sessionId"))
        workspace = workspace or optional_text(record.get("cwd"))
        branch = optional_text(record.get("gitBranch")) or branch
        at = parse_time(record.get("timestamp"))
        if at is not None:
            first_time = min(first_time or at, at)
            last_time = max(last_time or at, at)
        message = as_dict(record.get("message"))
        content = message.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
        entry = optional_text(record.get("uuid")) or f"line-{index}"
        message_id = optional_text(message.get("id"))
        metadata = {"sidechain": True} if record.get("isSidechain") is True else None
        if kind == "assistant":
            model = _real_model(message.get("model")) or model

        for number, raw in enumerate(blocks if isinstance(blocks, list) else []):
            block = as_dict(raw)
            block_type = str(block.get("type"))
            block_id = f"{entry}:{number}"
            if kind == "assistant":
                text = {
                    "thinking": lambda b=block: clean_text(b.get("thinking")),
                    "tool_use": lambda b=block: to_json(b.get("input")) or "{}",
                }.get(block_type, lambda b=block: blocks_text(b))()
                if block_type == "tool_use":
                    tool_names[str(block.get("id"))] = block.get("name")
                if message_id:
                    # Streaming can write the same block again under another uuid.
                    identity = str(block.get("id")) if block_type == "tool_use" else text
                    digest = hashlib.sha256(identity.encode()).hexdigest()
                    if (message_id, block_type, digest) in seen:
                        continue
                    seen.add((message_id, block_type, digest))
                log.add(
                    block_id,
                    "assistant",
                    text,
                    kind={"thinking": "thinking", "tool_use": "tool_call"}.get(block_type, "text"),
                    tool_name=block.get("name") if block_type == "tool_use" else None,
                    model=_real_model(message.get("model")),
                    created_at=at,
                    metadata=metadata,
                )
            elif block_type == "tool_result":
                result = block.get("content")
                log.add(
                    block_id,
                    "tool",
                    blocks_text(result),
                    kind="tool_result",
                    tool_name=tool_names.get(str(block.get("tool_use_id"))),
                    created_at=at,
                    metadata=metadata,
                )
            else:
                text = blocks_text(block)
                if block_type == "text":
                    in_project = in_project or is_envelope(text)
                    title = title or prompt_title(text)
                    spare_title = spare_title or fallback_title(text)
                log.add(block_id, "user", text, created_at=at, metadata=metadata)

    workspace = workspace or clean_text(project)
    details: dict[str, Any] = {"git_branch": branch, "skipped_lines": stats.bad_lines}
    if in_project:
        details["coordinator_worker"] = True
    if is_scratch_folder(workspace):
        details["scratch_cwd"] = workspace
        workspace = None
    if external_id and ":" in external_id:
        details["parent_session_id"] = external_id.split(":")[0]
    return CanonicalConversation(
        external_id=external_id or session or file.stem,
        title=_read_title(_title_file(file)) or custom_title or title or spare_title,
        category="project" if in_project else "code",
        workspace=workspace,
        model=model,
        source_path=clean_text(str(file)),
        created_at=first_time,
        updated_at=last_time,
        metadata={key: value for key, value in details.items() if value},
        messages=log.values(),
    )


def _real_model(value: Any) -> str | None:
    """Claude Code labels its own notices `<synthetic>`."""
    name = optional_text(value)
    return None if name == "<synthetic>" else name
