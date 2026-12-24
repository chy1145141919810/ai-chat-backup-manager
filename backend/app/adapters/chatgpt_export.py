"""Conversations from a ChatGPT data export (`conversations.json` and `group_chats.json`)."""

from __future__ import annotations

import json
import re
from typing import Any

from app.adapters.base import (
    CanonicalAttachment,
    CanonicalConversation,
    MessageKind,
    Role,
)
from app.adapters.local_files import (
    MessageLog,
    as_dict,
    as_list,
    clean_text,
    make_title,
    optional_text,
    parse_time,
)

_ROLES: dict[str, Role] = {
    "user": "user",
    "assistant": "assistant",
    "system": "system",
    "tool": "tool",
}
# Custom instructions and memories that are sent along with every conversation.
_CONTEXT = frozenset({"user_editable_context", "model_editable_context"})
# Private characters around references that only the web app can resolve, for example
# "\ue200cite\ue202turn0search1\ue201", and around the text that a reference belongs to.
_REFERENCE = re.compile("\ue200([^\ue200\ue201]*)\ue201")
_ENTITY = "entity\ue202"
_CONTROLS = re.compile("[\ue200-\ue20f]")


def parse_conversation(record: dict[str, Any]) -> CanonicalConversation:
    external_id = optional_text(record.get("id")) or optional_text(record.get("conversation_id"))
    if external_id is None:
        raise ValueError("conversation without an id")
    mapping = {key: as_dict(node) for key, node in as_dict(record.get("mapping")).items()}
    branch = _main_branch(mapping, record.get("current_node"))
    log = MessageLog()
    model = optional_text(record.get("default_model_slug"))
    for node_id in branch:
        message = as_dict(mapping[node_id].get("message"))
        if _is_shown(message):
            model = _add(log, node_id, message) or model
    others = [
        node
        for key, node in mapping.items()
        if key not in set(branch) and _is_shown(as_dict(node.get("message")))
    ]
    metadata = {
        "archived": record.get("is_archived") is True,
        # Edited or regenerated versions; only the branch shown in ChatGPT is archived.
        "other_branch_messages": len(others),
        # A project ("snorlax") or a custom GPT. The name of the field changed in 2026.
        "gizmo_id": optional_text(record.get("gizmo_id"))
        or optional_text(record.get("conversation_template_id")),
        "gizmo_type": optional_text(record.get("gizmo_type")),
    }
    return CanonicalConversation(
        external_id=external_id,
        origin="web_export",
        category="project" if metadata["gizmo_id"] else "chat",
        title=make_title(record.get("title")),
        model=model,
        created_at=parse_time(record.get("create_time")),
        updated_at=parse_time(record.get("update_time")),
        metadata={key: value for key, value in metadata.items() if value},
        messages=log.values(),
    )


def parse_group_chat(record: dict[str, Any]) -> CanonicalConversation:
    external_id = optional_text(record.get("id"))
    if external_id is None:
        raise ValueError("group chat without an id")
    # The newest message comes first, which decides between equal times.
    messages = [as_dict(item) for item in reversed(as_list(record.get("messages")))]
    times = [parse_time(message.get("created_at")) for message in messages]
    log = MessageLog()
    for index in sorted(
        range(len(messages)), key=lambda i: t.timestamp() if (t := times[i]) else 0
    ):
        message = messages[index]
        log.add(
            optional_text(message.get("id")) or f"message-{len(messages) - index}",
            _ROLES.get(str(message.get("role")), "user"),  # most likely one of the members
            _without_markers(clean_text(message.get("text"))),
            created_at=times[index],
            attachments=_group_attachments(message),
        )
    return CanonicalConversation(
        external_id=f"group:{external_id}",
        origin="web_export",
        category="chat",
        title=make_title(record.get("name")),
        created_at=parse_time(record.get("created_at")),
        updated_at=parse_time(record.get("updated_at")),
        metadata={"group_chat": True},
        messages=log.values(),
    )


def _main_branch(mapping: dict[str, dict[str, Any]], current: Any) -> list[str]:
    """Node ids from the first message to the one the conversation currently ends with."""
    if not isinstance(current, str) or current not in mapping:
        times = {
            key: parse_time(as_dict(node.get("message")).get("create_time"))
            for key, node in mapping.items()
        }
        # Nodes without a time keep their place in the file, before all others.
        return sorted(mapping, key=lambda key: t.timestamp() if (t := times[key]) else 0.0)
    path: dict[str, None] = {}
    node: Any = current
    while isinstance(node, str) and node in mapping and node not in path:
        path[node] = None
        node = mapping[node].get("parent")
    return list(reversed(path))


def _is_shown(message: dict[str, Any]) -> bool:
    return (
        bool(message)
        and as_dict(message.get("metadata")).get("is_visually_hidden_from_conversation") is not True
        and as_dict(message.get("content")).get("content_type") not in _CONTEXT
    )


def _add(log: MessageLog, node_id: str, message: dict[str, Any]) -> str | None:
    """Store one message and return the model that wrote it."""
    author = as_dict(message.get("author"))
    metadata = as_dict(message.get("metadata"))
    content = as_dict(message.get("content"))
    kind_of_content = content.get("content_type")
    role = _ROLES.get(str(author.get("role")), "assistant")
    recipient = optional_text(message.get("recipient")) or "all"
    text = _without_markers(_text(content))
    kind: MessageKind = "text"
    tool_name = None
    if kind_of_content in ("thoughts", "reasoning_recap"):
        kind = "thinking"
    elif role == "tool" or kind_of_content == "execution_output":
        kind, role, tool_name = "tool_result", "tool", author.get("name")
    elif role == "assistant" and recipient != "all":
        kind, tool_name = "tool_call", recipient
    elif kind_of_content == "code" and text.strip():
        language = clean_text(content.get("language"))
        text = f"```{'' if language == 'unknown' else language}\n{text}\n```"
    model = optional_text(metadata.get("model_slug")) if role == "assistant" else None
    log.add(
        optional_text(message.get("id")) or node_id,
        role,
        text,
        kind=kind,
        tool_name=tool_name,
        model=model,
        created_at=parse_time(message.get("create_time")),
        attachments=_attachments(metadata),
    )
    return model


def _without_markers(text: str) -> str:
    """Remove the private reference marks of the web app, but no text that people can read."""

    def readable(match: re.Match[str]) -> str:
        if match[1].startswith(_ENTITY):
            try:
                _, name, *_ = json.loads(match[1].removeprefix(_ENTITY))
            except (ValueError, TypeError, RecursionError):
                return ""
            return name if isinstance(name, str) else ""
        return ""

    return _CONTROLS.sub("", _REFERENCE.sub(readable, text))


def _text(content: dict[str, Any]) -> str:
    if thoughts := as_list(content.get("thoughts")):
        parts = [
            "\n".join(filter(None, (clean_text(t.get("summary")), clean_text(t.get("content")))))
            for t in map(as_dict, thoughts)
        ]
        return "\n\n".join(part for part in parts if part)
    if isinstance(content.get("parts"), list):
        return "\n".join(filter(None, map(_part, content["parts"])))
    for key in ("text", "result", "content"):
        if isinstance(content.get(key), str):
            return clean_text(content[key])
    return ""


def _part(part: Any) -> str:
    if isinstance(part, str):
        return clean_text(part)
    part = as_dict(part)
    if isinstance(part.get("text"), str):
        return clean_text(part["text"])
    kind = str(part.get("content_type", ""))
    return next((f"[{name}]" for name in ("image", "audio", "video") if name in kind), "")


def _attachments(metadata: dict[str, Any]) -> list[CanonicalAttachment]:
    found: dict[str, CanonicalAttachment] = {}
    for index, item in enumerate(map(as_dict, as_list(metadata.get("attachments")))):
        size = item.get("size")
        external_id = optional_text(item.get("id")) or f"attachment-{index}"
        found[external_id] = CanonicalAttachment(
            external_id=external_id,
            filename=optional_text(item.get("name")) or external_id,
            mime_type=optional_text(item.get("mime_type") or item.get("mimeType")),
            size_bytes=size if type(size) is int and size >= 0 else None,
        )
    return list(found.values())


def _group_attachments(message: dict[str, Any]) -> list[CanonicalAttachment]:
    found: dict[str, CanonicalAttachment] = {}
    for index, item in enumerate(map(as_dict, as_list(message.get("attachments")))):
        external_id = optional_text(item.get("target_id")) or f"attachment-{index}"
        name = optional_text(item.get("title")) or optional_text(item.get("type")) or external_id
        found[external_id] = CanonicalAttachment(external_id=external_id, filename=name)
    return list(found.values())
