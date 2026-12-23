"""Conversations from a Claude.ai data export (`conversations.json`)."""

from __future__ import annotations

from typing import Any

from app.adapters.base import CanonicalAttachment, CanonicalConversation
from app.adapters.local_files import (
    MessageLog,
    as_dict,
    as_list,
    blocks_text,
    clean_text,
    make_title,
    optional_text,
    parse_time,
    to_json,
)
from app.security import is_sensitive_path


def parse_conversation(record: dict[str, Any]) -> CanonicalConversation:
    external_id = optional_text(record.get("uuid"))
    if external_id is None:
        raise ValueError("conversation without a uuid")
    log = MessageLog()
    for index, message in enumerate(map(as_dict, as_list(record.get("chat_messages")))):
        _add(log, optional_text(message.get("uuid")) or f"message-{index}", message)
    return CanonicalConversation(
        external_id=external_id,
        origin="web_export",
        category="chat",
        title=make_title(record.get("name")),
        model=optional_text(record.get("model")),
        created_at=parse_time(record.get("created_at")),
        updated_at=parse_time(record.get("updated_at")),
        messages=log.values(),
    )


def _add(log: MessageLog, message_id: str, message: dict[str, Any]) -> None:
    role = "user" if message.get("sender") == "human" else "assistant"
    at = parse_time(message.get("created_at"))
    blocks = [as_dict(block) for block in as_list(message.get("content"))]
    attachments = _attachments(message)
    if not any(blocks_text(b).strip() for b in blocks if b.get("type") == "text"):
        # Older exports only have the plain text.
        blocks.append({"type": "text", "text": message.get("text")})
    tool_names: dict[str, Any] = {}
    for number, block in enumerate(blocks):
        block_id = f"{message_id}:{number}"
        kind = block.get("type")
        if kind == "thinking":
            text = _thinking_text(block)
            log.add(block_id, "assistant", text, kind="thinking", created_at=at)
        elif kind == "tool_use":
            tool_names[str(block.get("id"))] = block.get("name")
            log.add(
                block_id,
                "assistant",
                to_json(block.get("input")) or "{}",
                kind="tool_call",
                tool_name=block.get("name"),
                created_at=at,
            )
        elif kind == "tool_result":
            log.add(
                block_id,
                "tool",
                _result_text(block.get("content")),
                kind="tool_result",
                tool_name=block.get("name") or tool_names.get(str(block.get("tool_use_id"))),
                created_at=at,
            )
        else:
            # Also reached by `injected_prompt_block`, instructions added by the app. They have
            # no `text` and are left out, like hidden system messages.
            text = blocks_text(block)
            if text.strip():
                log.add(block_id, role, text, created_at=at, attachments=attachments)
                attachments = []
    # A message can consist of files alone.
    log.add(f"{message_id}:files", role, "", created_at=at, attachments=attachments)


def _thinking_text(block: dict[str, Any]) -> str:
    """The reasoning, or its summaries: newer exports often contain nothing else."""
    text = clean_text(block.get("thinking"))
    if text.strip():
        return text
    summaries = [clean_text(as_dict(s).get("summary")) for s in as_list(block.get("summaries"))]
    return "\n\n".join(summary for summary in summaries if summary.strip())


def _result_text(content: Any) -> str:
    if not isinstance(content, list):
        return blocks_text(content)
    parts = []
    for item in content:
        block = as_dict(item)
        if block.get("type") == "knowledge":  # a search hit
            parts += [clean_text(block.get(key)) for key in ("title", "url", "text")]
        elif block.get("type") == "local_resource":  # a file that a tool created
            name = clean_text(block.get("name"))
            parts.append(f"[file] {name}" if name and not is_sensitive_path(name) else "[file]")
        else:
            parts.append(blocks_text(item))
    return "\n".join(part for part in parts if part.strip())


def _attachments(message: dict[str, Any]) -> list[CanonicalAttachment]:
    found: dict[str, CanonicalAttachment] = {}
    for field in ("attachments", "files"):
        for index, item in enumerate(map(as_dict, as_list(message.get(field)))):
            size = item.get("file_size")
            external_id = (
                optional_text(item.get("file_uuid"))
                or optional_text(item.get("id"))
                or f"{field}-{index}"
            )
            found[external_id] = CanonicalAttachment(
                external_id=external_id,
                # Text pasted into the chat is exported as an attachment without a name.
                filename=optional_text(item.get("file_name")) or "pasted-text",
                mime_type=optional_text(item.get("file_type")),
                size_bytes=size if type(size) is int and size >= 0 else None,
            )
    return list(found.values())
