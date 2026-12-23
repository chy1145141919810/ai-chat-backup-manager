"""Claude projects from a `claude_code_cloud-*.zip` export.

Every project has a channel: a main timeline, where the coordinator answers, and threads that
branch off from single messages. Both become conversations with the project as workspace.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from app.adapters.base import CanonicalAttachment, CanonicalConversation, Role, ScanWarning
from app.adapters.exports import ExportError, ExportFile
from app.adapters.local_files import (
    MessageLog,
    as_dict,
    as_list,
    clean_text,
    make_title,
    optional_text,
    parse_time,
)
from app.security import is_sensitive_path
from app.titles import prompt_title

_ROOT = "claude_code_cloud"
_CHANNELS = f"{_ROOT}/channels/channels.json"
_MESSAGES = f"{_ROOT}/channels/messages.json"
_TRANSCRIPTS = f"{_ROOT}/channel_session_transcripts.json"
_UNKNOWN_PROJECT = "未命名项目"


def cloud_files(export: ExportFile) -> tuple[str, str] | None:
    """The channel and the message file, if this is an export of Claude projects."""
    names = set(export.names()) if export.is_zip else set()
    for name in sorted(names):
        if name == _MESSAGES or name.endswith(f"/{_MESSAGES}"):
            channels = name.removesuffix(_MESSAGES) + _CHANNELS
            if channels in names:
                return channels, name
    return None


def parse_cloud_export(path: Path) -> Iterator[CanonicalConversation | ScanWarning]:
    with ExportFile(path) as export:
        files = cloud_files(export)
        if files is None:
            return
        projects = {
            channel_id: channel
            for channel in map(as_dict, export.records(files[0], key=_ROOT))
            if (channel_id := optional_text(channel.get("channel_id")))
        }
        channels: dict[str, list[dict[str, Any]]] = defaultdict(list)
        unusable = 0
        for message in map(as_dict, export.records(files[1], key=_ROOT)):
            channel_id = optional_text(message.get("channel_id"))
            if channel_id and optional_text(message.get("message_id")):
                channels[channel_id].append(message)
            else:
                unusable += 1
        titles: dict[str, str] = {}
        transcripts = files[1].removesuffix(_MESSAGES) + _TRANSCRIPTS
        if transcripts in export.names():
            # Read last: it is by far the largest file, and the import works without it.
            try:
                for message_id, title in _thread_titles(export, transcripts):
                    titles[message_id] = title
            except ExportError as exc:
                yield ScanWarning(message=f"部分讨论串标题无法读取：{exc}")
    if unusable:
        yield ScanWarning(message=f"{unusable} 条项目消息缺少编号，已跳过")
    for channel_id, messages in channels.items():
        try:
            yield from _conversations(channel_id, projects.get(channel_id, {}), messages, titles)
        except (ValueError, TypeError, AttributeError) as exc:
            # The exception text may quote the conversation.
            yield ScanWarning(message=f"一个项目无法完整读取（{type(exc).__name__}）")


def _thread_titles(export: ExportFile, name: str) -> Iterator[tuple[str, str]]:
    """The titles that coordinators gave to threads, by the message a thread belongs to."""
    for record in export.records(name, key=_ROOT):
        for block in map(as_dict, as_list(as_dict(record).get("content"))):
            if block.get("type") != "tool_use" or block.get("name") != "start_thread":
                continue
            call = block.get("input")
            if isinstance(call, str):
                try:
                    call = json.loads(call)
                except (ValueError, RecursionError):
                    continue
            message_id = optional_text(as_dict(call).get("message_id"))
            title = make_title(as_dict(call).get("title"))
            if message_id and title:
                yield message_id, title


def _conversations(
    channel_id: str,
    channel: dict[str, Any],
    messages: list[dict[str, Any]],
    titles: dict[str, str],
) -> Iterator[CanonicalConversation]:
    content = as_dict(channel.get("content"))
    project = make_title(content.get("name"))
    details = {"channel_id": channel_id, "topic": optional_text(content.get("topic"))}
    metadata = {key: value for key, value in details.items() if value}

    # A message that starts a thread, or could, names itself as the root in current exports.
    # Only those that were answered are threads; the others are entries of the timeline.
    replies: dict[str, list[dict[str, Any]]] = defaultdict(list)
    roots: dict[str, dict[str, Any]] = {}
    for message in messages:
        message_id = clean_text(message["message_id"])
        root_id = optional_text(message.get("thread_root_message_id")) or message_id
        if root_id == message_id:
            roots[message_id] = message
        else:
            replies[root_id].append(message)

    timeline = [
        message
        for message_id, message in roots.items()
        # Older or partial data may lack the flag; without replies there is no other place.
        if message.get("in_timeline") is True or message_id not in replies
    ]
    if timeline:
        yield _conversation(
            f"cloud:{channel_id}:main",
            f"{project or _UNKNOWN_PROJECT} · 协调者",
            project,
            metadata,
            timeline,
        )
    for root_id, answers in replies.items():
        root = roots.get(root_id)
        yield _conversation(
            f"cloud:{channel_id}:thread:{root_id}",
            titles.get(root_id)
            or (prompt_title(_text(root)) if root else None)
            or project
            or _UNKNOWN_PROJECT,
            project,
            metadata,
            [root, *answers] if root else answers,
        )


def _conversation(
    external_id: str,
    title: str,
    workspace: str | None,
    metadata: dict[str, Any],
    messages: Iterable[dict[str, Any]],
) -> CanonicalConversation:
    log = MessageLog()
    times = []
    # The export is not in order. Times are UTC in one format; the id settles equal ones.
    for message in sorted(
        messages, key=lambda m: (clean_text(m.get("created_at")), clean_text(m["message_id"]))
    ):
        at = parse_time(message.get("created_at"))
        times += [time for time in (at, parse_time(message.get("edited_at"))) if time]
        log.add(
            clean_text(message["message_id"]),
            _role(message),
            _text(message) or ("[file]" if as_list(message.get("attachments")) else ""),
            created_at=at,
            attachments=_attachments(message),
        )
    return CanonicalConversation(
        external_id=external_id,
        origin="web_export",
        category="project",
        title=title,
        workspace=workspace,
        created_at=min(times, default=None),
        updated_at=max(times, default=None),
        metadata=metadata,
        messages=log.values(),
    )


def _text(message: dict[str, Any]) -> str:
    return clean_text(message.get("text")) or clean_text(as_dict(message.get("notice")).get("text"))


def _role(message: dict[str, Any]) -> Role:
    if message.get("author_account_uuid"):
        return "user"
    # Notices are status lines of the application, for example that a thread was started.
    if not clean_text(message.get("text")) and message.get("notice"):
        return "system"
    return "assistant"  # an agent or a routine; some messages of agents name no author


def _attachments(message: dict[str, Any]) -> list[CanonicalAttachment]:
    found = {}
    for position, item in enumerate(map(as_dict, as_list(message.get("attachments")))):
        name = optional_text(item.get("name")) or "file"
        if is_sensitive_path(name):
            continue
        size = item.get("size_bytes")
        kind = "output" if item.get("is_output") is True else "input"
        index = item.get("index")
        external_id = f"{kind}-{index if type(index) is int else position}"
        if external_id in found:
            external_id = f"{external_id}-{position}"
        found[external_id] = CanonicalAttachment(
            external_id=external_id,
            filename=name,
            mime_type=optional_text(item.get("mime_type")),
            size_bytes=size if type(size) is int and size >= 0 else None,
        )
    return list(found.values())
